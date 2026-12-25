package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"encoding/json"
	"flag"
	"fmt"
	"hash/fnv"
	"html"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var (
	reRecordID = regexp.MustCompile(`"record_ID"\s*:\s*"([^"]+)"|"record_id"\s*:\s*"([^"]+)"`)
	reType     = regexp.MustCompile(`"type"\s*:\s*"([^"]+)"`)
	reTracked  = regexp.MustCompile(`"name"\s*:\s*"((?:[^"\\]|\\.)*)"`)
	reRouteID  = regexp.MustCompile(`"id"\s*:\s*"((?:[^"\\]|\\.)*)"`)
	reRouteURL = regexp.MustCompile(`"url"\s*:\s*"((?:[^"\\]|\\.)*)"`)
	reHref     = regexp.MustCompile(`href="([^"]+)"`)
)

type rawFile struct {
	path string
	unit string
}

func listRawFiles(root string) ([]rawFile, error) {
	entries, err := os.ReadDir(root)
	if err != nil {
		return nil, err
	}
	files := []rawFile{}
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		dir := filepath.Join(root, e.Name())
		sub, err := os.ReadDir(dir)
		if err != nil {
			continue
		}
		has := false
		for _, se := range sub {
			if !se.IsDir() && strings.HasSuffix(se.Name(), ".txt") && se.Name() != "index.txt" {
				has = true
				break
			}
		}
		if !has {
			continue
		}
		for _, se := range sub {
			if se.IsDir() || !strings.HasSuffix(se.Name(), ".txt") || se.Name() == "index.txt" {
				continue
			}
			files = append(files, rawFile{path: filepath.Join(dir, se.Name()), unit: strings.ToUpper(e.Name())})
		}
	}
	if len(files) == 0 {
		for _, e := range entries {
			if !e.IsDir() {
				continue
			}
			dir := filepath.Join(root, e.Name())
			sub, err := os.ReadDir(dir)
			if err != nil {
				continue
			}
			for _, se := range sub {
				if se.IsDir() || !strings.HasSuffix(se.Name(), ".txt") || se.Name() == "index.txt" {
					continue
				}
				files = append(files, rawFile{path: filepath.Join(dir, se.Name()), unit: strings.ToUpper(e.Name())})
			}
		}
	}
	sort.Slice(files, func(i, j int) bool { return files[i].path < files[j].path })
	return files, nil
}

func slugify(s string) string {
	s = strings.ToLower(strings.TrimSpace(s))
	var b strings.Builder
	lastDash := true
	for _, r := range s {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			b.WriteRune(r)
			lastDash = false
		} else if !lastDash {
			b.WriteByte('-')
			lastDash = true
		}
	}
	out := strings.Trim(b.String(), "-")
	if out == "" { out = "item" }
	return out
}

func routeName(mode, rid, unit string) string {
	if mode == "agent" {
		h := fnv.New32a()
		h.Write([]byte(rid))
		return fmt.Sprintf("r/%02x/%s", h.Sum32()&0xff, rid)
	}
	return "object/" + slugify(unit) + "/" + rid
}

func ctxPath(root, mode, name string) string {
	return filepath.Join(root, "generated", "data", "routes", name+".json")
}

func canonicalRIDLine(line []byte) string {
	if !bytes.Contains(line, []byte(`"record_ID"`)) && !bytes.Contains(line, []byte(`"record_id"`)) {
		return ""
	}
	m := reRecordID.FindSubmatch(line)
	if m == nil {
		return ""
	}
	if len(m[1]) > 0 {
		return string(m[1])
	}
	return string(m[2])
}

func rawTypeLine(line []byte) string {
	m := reType.FindSubmatch(line)
	if m == nil {
		return ""
	}
	return string(m[1])
}

type sampleRec struct {
	RID, Unit, Type, Title, Line, CanonKey string
}

func main() {
	var opt struct {
		root, raw, mode, out string
		sample               int
		workers              int
		skipOutputs          bool
		fastFiles            bool
	}
	flag.StringVar(&opt.root, "root", ".", "project root")
	flag.StringVar(&opt.raw, "raw", "", "raw root")
	flag.StringVar(&opt.mode, "mode", "faithful", "faithful or agent")
	flag.StringVar(&opt.out, "out", "", "report JSON path")
	flag.IntVar(&opt.sample, "sample", 240, "deterministic sample target")
	flag.IntVar(&opt.workers, "workers", 0, "workers")
	flag.BoolVar(&opt.skipOutputs, "skip-outputs", false, "skip output HTML existence scan")
	flag.BoolVar(&opt.fastFiles, "fast-files", false, "verify per-shard file counts plus sampled stat instead of 34M random stats")
	flag.Parse()
	if opt.out == "" {
		opt.out = filepath.Join(opt.root, "generated", "verify-go-report.json")
	}
	if opt.raw == "" {
		opt.raw = "/data/raw/metadata/edan"
	}
	if opt.workers <= 0 {
		opt.workers = runtime.NumCPU()
	}
	t0 := time.Now()
	files, err := listRawFiles(opt.raw)
	if err != nil {
		fail(err)
	}
	if len(files) == 0 {
		fail(fmt.Errorf("no raw files under %s", opt.raw))
	}
	canonical := make(map[string]string, 18000000)
	samplesByRID := map[string]sampleRec{}
	var mu sync.Mutex
	var rawRecords, rawInvalid int64
	unitCounts := map[string]int{}
	typeCounts := map[string]int{}
	var unitMu sync.Mutex
	fileCh := make(chan rawFile)
	var wg sync.WaitGroup
	for w := 0; w < opt.workers; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			localCanon := map[string]string{}
			localSamples := map[string]sampleRec{}
			localUnits := map[string]int{}
			localTypes := map[string]int{}
			for f := range fileCh {
				fh, err := os.Open(f.path)
				if err != nil {
					continue
				}
				sc := bufio.NewScanner(fh)
				sc.Buffer(make([]byte, 256*1024), 32*1024*1024)
				seenUnitType := map[string]bool{}
				lineNo := 0
				for sc.Scan() {
					lineNo++
					line := sc.Bytes()
					rid := canonicalRIDLine(line)
					if rid == "" || strings.ContainsAny(rid, "/\\") {
						atomic.AddInt64(&rawInvalid, 1)
						continue
					}
					atomic.AddInt64(&rawRecords, 1)
					ckey := strings.ToLower(f.unit) + "\x00" + filepath.Base(f.path) + "\x00" + fmt.Sprintf("%010d", lineNo)
					if old, ok := localCanon[rid]; !ok || ckey < old {
						localCanon[rid] = ckey
					}
					localUnits[f.unit]++
					typ := rawTypeLine(line)
					localTypes[typ]++
					key := f.unit + "\x00" + typ
					wantSample := false
					if !seenUnitType[key] {
						seenUnitType[key] = true
						wantSample = true
					}
					if !wantSample && opt.sample > 0 {
						h := fnv.New32a()
						h.Write([]byte(rid))
						if int(h.Sum32()%200000) == 0 {
							wantSample = true
						}
					}
					if wantSample {
						var rec map[string]any
						if json.Unmarshal(line, &rec) == nil {
							title := ""
							if c, ok := rec["content"].(map[string]any); ok {
								if dnr, ok := c["descriptiveNonRepeating"].(map[string]any); ok {
									if tt, ok := dnr["title"].(map[string]any); ok {
										title, _ = tt["content"].(string)
									}
								}
								if title == "" {
									title, _ = c["title"].(string)
								}
							}
							if title == "" {
								title, _ = rec["title"].(string)
							}
							if old, ok := localSamples[rid]; !ok || ckey < old.CanonKey {
								localSamples[rid] = sampleRec{RID: rid, Unit: f.unit, Type: typ, Title: title, Line: string(line), CanonKey: ckey}
							}
						}
					}
				}
				fh.Close()
			}
			mu.Lock()
			for rid, k := range localCanon {
				if old, ok := canonical[rid]; !ok || k < old {
					canonical[rid] = k
				}
			}
			for rid, v := range localSamples {
				if old, ok := samplesByRID[rid]; !ok || v.CanonKey < old.CanonKey {
					samplesByRID[rid] = v
				}
			}
			mu.Unlock()
			unitMu.Lock()
			for k, v := range localUnits {
				unitCounts[k] += v
			}
			for k, v := range localTypes {
				typeCounts[k] += v
			}
			unitMu.Unlock()
		}()
	}
	for _, f := range files {
		fileCh <- f
	}
	close(fileCh)
	wg.Wait()
	expected := make(map[string]struct{}, len(canonical))
	samples := map[string]sampleRec{}
	for rid, ckey := range canonical {
		parts := strings.SplitN(ckey, "\x00", 2)
		unit := strings.ToUpper(parts[0])
		expected[routeName(opt.mode, rid, unit)] = struct{}{}
		if sr, ok := samplesByRID[rid]; ok && sr.CanonKey == ckey {
			samples[routeName(opt.mode, rid, unit)] = sr
		}
	}
	rawDups := rawRecords - int64(len(canonical))
	canonical = nil
	samplesByRID = nil
	runtime.GC()
	rawScanSec := time.Since(t0).Seconds()
	fmt.Fprintf(os.Stderr, "raw scan: %d records, %d unique, %d dup, %d invalid in %.1fs\n", rawRecords, len(expected), rawDups, rawInvalid, rawScanSec)

	// tracked verification
	tTracked := time.Now()
	trackedPath := filepath.Join(opt.root, ".nift", "tracked.json")
	tf, err := os.Open(trackedPath)
	if err != nil {
		fail(err)
	}
	trackedRecords := make(map[string]struct{}, len(expected))
	trackedPages := map[string]struct{}{}
	var trackedTotal, trackedDup int64
	sc := bufio.NewScanner(tf)
	sc.Buffer(make([]byte, 128*1024), 16*1024*1024)
	for sc.Scan() {
		line := sc.Bytes()
		m := reTracked.FindSubmatch(line)
		if m == nil {
			continue
		}
		name := string(m[1])
		if strings.HasPrefix(name, "object/") || strings.HasPrefix(name, "r/") {
			trackedTotal++
			if _, dup := trackedRecords[name]; dup {
				trackedDup++
			} else {
				trackedRecords[name] = struct{}{}
			}
		} else if name != "" {
			trackedPages[name] = struct{}{}
		}
	}
	tf.Close()
	var missingTracked, extraTracked int64
	for n := range expected {
		if _, ok := trackedRecords[n]; !ok {
			missingTracked++
		}
	}
	for n := range trackedRecords {
		if _, ok := expected[n]; !ok {
			extraTracked++
		}
	}
	free := func(m map[string]struct{}) { for k := range m { delete(m, k) } }
	_ = free
	fmt.Fprintf(os.Stderr, "tracked: %d record entries, %d pages, missing=%d extra=%d dup=%d in %.1fs\n", trackedTotal, len(trackedPages), missingTracked, extraTracked, trackedDup, time.Since(tTracked).Seconds())

	// context + output existence parallel
	tFiles := time.Now()
	var missingCtx, missingOut, checkedCtx, checkedOut int64
	var extraCtx, extraOut int64
	if opt.fastFiles {
		// Count expected names per shard directory, list actual directory entries
		// sequentially, compare counts, and stat a deterministic sample.
		expCtx := map[string]int{}
		expOut := map[string]int{}
		for n := range expected {
			dir := filepath.Dir(n)
			expCtx[dir]++
			if !opt.skipOutputs { expOut[dir]++ }
		}
		for dir, want := range expCtx {
			entries, err := os.ReadDir(filepath.Join(opt.root, "generated", "data", "routes", dir))
			got := 0
			if err == nil {
				for _, e := range entries {
					if !e.IsDir() && strings.HasSuffix(e.Name(), ".json") { got++ }
				}
			}
			checkedCtx += int64(got)
			if got < want { missingCtx += int64(want - got) }
			if got > want { extraCtx += int64(got - want) }
		}
		if !opt.skipOutputs {
			for dir, want := range expOut {
				entries, err := os.ReadDir(filepath.Join(opt.root, "public", dir))
				got := 0
				if err == nil {
					for _, e := range entries {
						if !e.IsDir() && strings.HasSuffix(e.Name(), ".html") { got++ }
					}
				}
				checkedOut += int64(got)
				if got < want { missingOut += int64(want - got) }
				if got > want { extraOut += int64(got - want) }
			}
		}
		// deterministic sample stat (up to ~5000 names)
		sampleN := 5000
		if len(expected) < sampleN { sampleN = len(expected) }
		if sampleN > 0 {
			step := len(expected) / sampleN
			if step < 1 { step = 1 }
			idx := 0
			for n := range expected {
				if idx%step == 0 {
					if _, err := os.Stat(ctxPath(opt.root, opt.mode, n)); err != nil { missingCtx++ }
					if !opt.skipOutputs {
						if _, err := os.Stat(filepath.Join(opt.root, "public", n+".html")); err != nil { missingOut++ }
					}
				}
				idx++
			}
		}
		fmt.Fprintf(os.Stderr, "files(fast): shard counts checked ctx=%d missing=%d extra=%d; out=%d missing=%d extra=%d in %.1fs\n", checkedCtx, missingCtx, extraCtx, checkedOut, missingOut, extraOut, time.Since(tFiles).Seconds())
	}
	checkFiles := func(workers int, checkOut bool) {
		ch := make(chan string, workers*4)
		var wg2 sync.WaitGroup
		for i := 0; i < workers; i++ {
			wg2.Add(1)
			go func() {
				defer wg2.Done()
				for name := range ch {
					if _, err := os.Stat(ctxPath(opt.root, opt.mode, name)); err != nil {
						atomic.AddInt64(&missingCtx, 1)
					}
					atomic.AddInt64(&checkedCtx, 1)
					if checkOut {
						if _, err := os.Stat(filepath.Join(opt.root, "public", name+".html")); err != nil {
							atomic.AddInt64(&missingOut, 1)
						}
						atomic.AddInt64(&checkedOut, 1)
					}
				}
			}()
		}
		for n := range expected {
			ch <- n
		}
		close(ch)
		wg2.Wait()
	}
	if !opt.fastFiles {
		checkFiles(opt.workers*2, !opt.skipOutputs)
		fmt.Fprintf(os.Stderr, "files: ctx checked=%d missing=%d; out checked=%d missing=%d in %.1fs\n", checkedCtx, missingCtx, checkedOut, missingOut, time.Since(tFiles).Seconds())
	}

	// routes verification
	tRoutes := time.Now()
	routesDir := filepath.Join(opt.root, "generated", "routes", "units")
	routesSeen := make(map[string]struct{}, len(expected))
	var routeLines, routeDup, routeExtra, routeMissing, routeBadURL int64
	routeFiles, _ := filepath.Glob(filepath.Join(routesDir, "*.jsonl"))
	sort.Strings(routeFiles)
	for _, rf := range routeFiles {
		if filepath.Base(rf) == "pages.jsonl" {
			continue
		}
		f, err := os.Open(rf)
		if err != nil {
			continue
		}
		s := bufio.NewScanner(f)
		s.Buffer(make([]byte, 64*1024), 8*1024*1024)
		for s.Scan() {
			line := s.Bytes()
			m := reRouteID.FindSubmatch(line)
			if m == nil {
				continue
			}
			name := string(m[1])
			routeLines++
			if _, ok := expected[name]; !ok {
				routeExtra++
				continue
			}
			if _, dup := routesSeen[name]; dup {
				routeDup++
			} else {
				routesSeen[name] = struct{}{}
			}
			if um := reRouteURL.FindSubmatch(line); um == nil || !strings.HasPrefix(string(um[1]), "/") {
				routeBadURL++
			}
		}
		f.Close()
	}
	for n := range expected {
		if _, ok := routesSeen[n]; !ok {
			routeMissing++
		}
	}
	// pages routes
	pagesRoutes := filepath.Join(routesDir, "pages.jsonl")
	var pageRouteCount, pageRouteExtra int64
	if f, err := os.Open(pagesRoutes); err == nil {
		s := bufio.NewScanner(f)
		for s.Scan() {
			line := s.Bytes()
			m := reRouteID.FindSubmatch(line)
			if m == nil {
				continue
			}
			pageRouteCount++
			if _, ok := trackedPages[string(m[1])]; !ok {
				pageRouteExtra++
			}
		}
		f.Close()
	}
	fmt.Fprintf(os.Stderr, "routes: lines=%d seen=%d missing=%d extra=%d dup=%d badurl=%d pages=%d page_extra=%d in %.1fs\n", routeLines, len(routesSeen), routeMissing, routeExtra, routeDup, routeBadURL, pageRouteCount, pageRouteExtra, time.Since(tRoutes).Seconds())

	// sample content verification
	sampleKeys := make([]string, 0, len(samples))
	for k := range samples {
		sampleKeys = append(sampleKeys, k)
	}
	sort.Strings(sampleKeys)
	if len(sampleKeys) > opt.sample {
		// keep deterministic hash-selected subset if too many
		sort.Slice(sampleKeys, func(i, j int) bool {
			hi, hj := fnv.New32a(), fnv.New32a()
			hi.Write([]byte(sampleKeys[i]))
			hj.Write([]byte(sampleKeys[j]))
			return hi.Sum32() < hj.Sum32()
		})
		sampleKeys = sampleKeys[:opt.sample]
		sort.Strings(sampleKeys)
	}
	type sampleResult struct {
		Name     string `json:"name"`
		RID      string `json:"rid"`
		Unit     string `json:"unit"`
		Type     string `json:"type"`
		OK       bool   `json:"ok"`
		Problems []string `json:"problems,omitempty"`
	}
	sampleResults := make([]sampleResult, 0, len(sampleKeys))
	var sampleFail int64
	for _, name := range sampleKeys {
		sr := sampleRec{}
		sr = samples[name]
		res := sampleResult{Name: name, RID: sr.RID, Unit: sr.Unit, Type: sr.Type, OK: true}
		addProb := func(p string) { res.OK = false; res.Problems = append(res.Problems, p) }
		cb, err := os.ReadFile(ctxPath(opt.root, opt.mode, name))
		if err != nil {
			addProb("context missing")
		} else {
			var ctx map[string]any
			if err := json.Unmarshal(cb, &ctx); err != nil {
				addProb("context invalid json")
			} else {
				if s, _ := ctx["rid"].(string); s != sr.RID { addProb("context rid mismatch") }
				if s, _ := ctx["u"].(string); s != sr.Unit { addProb("context unit mismatch") }
				if s, _ := ctx["ty"].(string); s != sr.Type { addProb("context type mismatch") }
				fact := ""
				if x, ok := ctx["x"].(string); ok {
					fact = x
				}
				if secs, ok := ctx["sections"].([]any); ok {
					parts := []string{}
					for _, s := range secs {
						if pair, ok := s.([]any); ok && len(pair) == 2 {
							parts = append(parts, fmt.Sprint(pair[1]))
						}
					}
					fact = strings.Join(parts, "\n")
				}
				if fact == "" { addProb("no facts text") }
				if sr.Title != "" {
					ct, _ := ctx["t"].(string)
					if strings.TrimSpace(ct) != strings.TrimSpace(sr.Title) {
						addProb("context title mismatch")
					}
				}
				var raw map[string]any
				if json.Unmarshal([]byte(sr.Line), &raw) == nil {
					// verify a bounded set of freetext contents are preserved
					if c, ok := raw["content"].(map[string]any); ok {
						if ft, ok := c["freetext"].(map[string]any); ok {
							checked := 0
							for _, v := range ft {
								arr, ok := v.([]any)
								if !ok { continue }
								for _, it := range arr {
									if m, ok := it.(map[string]any); ok {
										if content, ok := m["content"].(string); ok && len(content) > 3 {
											needle := strings.TrimSpace(content)
											if !strings.Contains(fact, needle) {
												addProb("freetext content missing: " + truncate(needle, 60))
											}
											checked++
											if checked >= 8 { break }
										}
									}
									if checked >= 8 { break }
								}
								if checked >= 8 { break }
							}
						}
					}
				}
				if lic, ok := ctx["lic"].(map[string]any); ok {
					if s, _ := lic["access"].(string); s == "" { addProb("licence access missing") }
				} else { addProb("licence missing") }
			}
		}
		htmlPath := filepath.Join(opt.root, "public", name+".html")
		if hb, err := os.ReadFile(htmlPath); err != nil {
			addProb("output html missing")
		} else {
			h := string(hb)
			if !strings.Contains(h, "<html lang=") { addProb("html lang missing") }
			if !strings.Contains(h, "name=\"viewport\"") { addProb("viewport missing") }
			if !strings.Contains(h, sr.RID) { addProb("rid missing in html") }
			if !strings.Contains(h, "Metadata") && !strings.Contains(h, "licence") && !strings.Contains(h, "Licence") {
				addProb("rights notice missing")
			}
			if strings.Contains(h, "<img") { addProb("img tag present (media must not be embedded)") }
			if sr.Title != "" {
				esc := html.EscapeString(sr.Title)
				if !strings.Contains(h, esc) && !strings.Contains(h, sr.Title) {
					addProb("title missing/unescaped in html")
				}
				if strings.Contains(sr.Title, "<script") && strings.Contains(h, "<script") && strings.Contains(h, sr.Title) {
					addProb("unescaped script from metadata")
				}
			}
			if strings.Contains(h, "http://") && strings.Contains(h, "thumbnail") {
				// metadata text may include URLs; only flag actual img tags above
			}
		}
		if !res.OK { atomic.AddInt64(&sampleFail, 1) }
		sampleResults = append(sampleResults, res)
	}
	// sample internal links / anchors check (pages and sampled records)
	internalLinkChecked, internalLinkBroken := 0, 0
	checkLinks := func(rel string) {
		p := filepath.Join(opt.root, "public", rel)
		b, err := os.ReadFile(p)
		if err != nil { return }
		matches := reHref.FindAllStringSubmatch(string(b), -1)
		for _, m := range matches {
			href := html.UnescapeString(m[1])
			if strings.HasPrefix(href, "http://") || strings.HasPrefix(href, "https://") || strings.HasPrefix(href, "mailto:") || strings.HasPrefix(href, "#") || strings.HasPrefix(href, "/api/") {
				continue
			}
			if i := strings.Index(href, "#"); i >= 0 {
				anchor := href[i+1:]
				href = href[:i]
				if href == "" {
					if anchor != "" && !strings.Contains(string(b), "id=\""+anchor+"\"") {
						internalLinkBroken++
					}
					internalLinkChecked++
					continue
				}
			}
			if i := strings.Index(href, "?"); i >= 0 {
				href = href[:i]
			}
			if strings.HasPrefix(href, "/") {
				cand := filepath.Join(opt.root, "public", strings.TrimPrefix(href, "/"))
				cands := []string{cand, cand + ".html", filepath.Join(cand, "index.html")}
				ok := false
				for _, c := range cands {
					if st, err := os.Stat(c); err == nil && !st.IsDir() { ok = true; break }
				}
				internalLinkChecked++
				if !ok { internalLinkBroken++ }
			}
		}
	}
	for _, rel := range []string{"index.html", "search.html", "about.html", "rights.html", "developers.html"} {
		checkLinks(rel)
	}
	for _, name := range sampleKeys {
		checkLinks(name + ".html")
	}
	// pages tracked vs tracked.json
	var pageCount int
	for range trackedPages { pageCount++ }
	failures := []string{}
	if rawInvalid > 0 { failures = append(failures, fmt.Sprintf("invalid raw ids: %d", rawInvalid)) }
	if missingTracked > 0 { failures = append(failures, fmt.Sprintf("missing tracked: %d", missingTracked)) }
	if extraTracked > 0 { failures = append(failures, fmt.Sprintf("extra tracked: %d", extraTracked)) }
	if trackedDup > 0 { failures = append(failures, fmt.Sprintf("duplicate tracked: %d", trackedDup)) }
	if missingCtx > 0 { failures = append(failures, fmt.Sprintf("missing contexts: %d", missingCtx)) }
	if missingOut > 0 { failures = append(failures, fmt.Sprintf("missing outputs: %d", missingOut)) }
	if extraCtx > 0 { failures = append(failures, fmt.Sprintf("extra contexts: %d", extraCtx)) }
	if extraOut > 0 { failures = append(failures, fmt.Sprintf("extra outputs: %d", extraOut)) }
	if routeMissing > 0 { failures = append(failures, fmt.Sprintf("missing routes: %d", routeMissing)) }
	if routeExtra > 0 { failures = append(failures, fmt.Sprintf("extra routes: %d", routeExtra)) }
	if routeDup > 0 { failures = append(failures, fmt.Sprintf("duplicate routes: %d", routeDup)) }
	if routeBadURL > 0 { failures = append(failures, fmt.Sprintf("bad route urls: %d", routeBadURL)) }
	if pageRouteExtra > 0 { failures = append(failures, fmt.Sprintf("extra page routes: %d", pageRouteExtra)) }
	if sampleFail > 0 { failures = append(failures, fmt.Sprintf("sample content failures: %d", sampleFail)) }
	if internalLinkBroken > 0 { failures = append(failures, fmt.Sprintf("broken sampled internal links: %d", internalLinkBroken)) }
	report := map[string]any{
		"ok": len(failures) == 0, "failures": failures, "mode": opt.mode,
		"seconds": round3(time.Since(t0).Seconds()), "raw_scan_seconds": round3(rawScanSec),
		"raw_records": rawRecords, "unique_record_ids": len(expected), "duplicate_extra_occurrences": rawDups,
		"raw_invalid": rawInvalid, "units": unitCounts, "types": typeCounts,
		"tracked_records": trackedTotal, "tracked_pages": pageCount, "tracked_duplicates": trackedDup,
		"missing_tracked": missingTracked, "extra_tracked": extraTracked,
		"contexts_checked": checkedCtx, "missing_contexts": missingCtx, "extra_contexts": extraCtx,
		"outputs_checked": checkedOut, "missing_outputs": missingOut, "extra_outputs": extraOut,
		"file_check_mode": func() string { if opt.fastFiles { return "fast-shard-counts+sample" }; return "exhaustive-stat" }(),
		"route_lines": routeLines, "routes_seen": len(routesSeen), "missing_routes": routeMissing,
		"extra_routes": routeExtra, "duplicate_routes": routeDup, "bad_route_urls": routeBadURL,
		"page_routes": pageRouteCount, "page_route_extra": pageRouteExtra,
		"sample_size": len(sampleKeys), "sample_failures": sampleFail,
		"internal_links_checked": internalLinkChecked, "internal_links_broken": internalLinkBroken,
		"sample_results": sampleResults,
	}
	b, _ := json.MarshalIndent(report, "", "  ")
	os.MkdirAll(filepath.Dir(opt.out), 0755)
	os.WriteFile(opt.out, append(b, '\n'), 0644)
	fmt.Fprintf(os.Stderr, "verify: ok=%v failures=%v\n", len(failures) == 0, failures)
	if len(failures) > 0 { os.Exit(1) }
}

func truncate(s string, n int) string {
	if len(s) > n { return s[:n] + "..." }
	return s
}

func round3(f float64) float64 { return float64(int(f*1000+0.5)) / 1000 }

func fail(err error) {
	fmt.Fprintln(os.Stderr, "verify error:", err)
	os.Exit(1)
}

var _ = gzip.NewReader
