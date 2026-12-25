package main

import (
	"bufio"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"math/rand"
	"net/http"
	"os"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

func pct(sorted []float64, p float64) float64 {
	if len(sorted) == 0 { return 0 }
	i := int(float64(len(sorted)-1) * p / 100.0)
	if i < 0 { i = 0 }
	if i >= len(sorted) { i = len(sorted) - 1 }
	return sorted[i]
}

func main() {
	var urlsFile, base, out string
	var conc int
	var dur time.Duration
	flag.StringVar(&urlsFile, "urls", "", "file with one URL path per line")
	flag.StringVar(&base, "base", "http://127.0.0.1:8080", "base URL")
	flag.IntVar(&conc, "c", 50, "concurrency")
	flag.DurationVar(&dur, "d", 10*time.Second, "duration")
	flag.StringVar(&out, "out", "", "JSON output path")
	flag.Parse()
	f, err := os.Open(urlsFile)
	if err != nil { fmt.Fprintln(os.Stderr, err); os.Exit(1) }
	paths := []string{}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		s := strings.TrimSpace(sc.Text())
		if s != "" { paths = append(paths, s) }
	}
	f.Close()
	if len(paths) == 0 { fmt.Fprintln(os.Stderr, "no urls"); os.Exit(1) }
	tr := &http.Transport{MaxIdleConns: conc * 2, MaxIdleConnsPerHost: conc * 2, IdleConnTimeout: 90 * time.Second, DisableCompression: false}
	client := &http.Client{Transport: tr, Timeout: 30 * time.Second}
	start := time.Now()
	deadline := start.Add(dur)
	var wg sync.WaitGroup
	var reqs, errs, bytesTotal int64
	statuses := map[int]int64{}
	var mu sync.Mutex
	latCh := make(chan []float64, conc)
	for w := 0; w < conc; w++ {
		wg.Add(1)
		go func(seed int64) {
			defer wg.Done()
			rng := rand.New(rand.NewSource(seed))
			lats := make([]float64, 0, 1024)
			for time.Now().Before(deadline) {
				p := paths[rng.Intn(len(paths))]
				u := base + p
				t := time.Now()
				resp, err := client.Get(u)
				if err != nil {
					atomic.AddInt64(&errs, 1)
					lats = append(lats, float64(time.Since(t).Microseconds())/1000.0)
					continue
				}
				n, _ := io.Copy(io.Discard, resp.Body)
				resp.Body.Close()
				ms := float64(time.Since(t).Microseconds()) / 1000.0
				lats = append(lats, ms)
				atomic.AddInt64(&reqs, 1)
				atomic.AddInt64(&bytesTotal, n)
				mu.Lock()
				statuses[resp.StatusCode]++
				mu.Unlock()
			}
			latCh <- lats
		}(int64(w + 1))
	}
	wg.Wait()
	close(latCh)
	all := []float64{}
	for l := range latCh { all = append(all, l...) }
	sort.Float64s(all)
	wall := time.Since(start).Seconds()
	res := map[string]any{
		"requests": reqs, "errors": errs, "wall_s": round3(wall), "rps": round3(float64(reqs) / wall),
		"concurrency": conc, "url_count": len(paths), "bytes_received": bytesTotal,
		"statuses": statuses,
		"latency_ms": map[string]any{"p50": round3(pct(all, 50)), "p95": round3(pct(all, 95)), "p99": round3(pct(all, 99)), "p999": round3(pct(all, 99.9)), "mean": round3(mean(all)), "max": round3(pct(all, 100))},
	}
	b, _ := json.MarshalIndent(res, "", "  ")
	if out != "" { os.WriteFile(out, append(b, '\n'), 0644) }
	fmt.Println(string(b))
}

func mean(v []float64) float64 { if len(v)==0 { return 0 }; s:=0.0; for _,x:=range v { s+=x }; return s/float64(len(v)) }
func round3(f float64) float64 { return float64(int(f*1000+0.5))/1000 }
