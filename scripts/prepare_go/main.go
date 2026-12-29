package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"hash/fnv"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const niftVersion = "v4.21.0"

const (
	ctxPrefix      = "generated/data/routes/"
	routesDir      = "generated/routes/units"
	searchDir      = "generated/search"
	statsPath      = "generated/stats.json"
	changesPath    = "generated/changes.jsonl"
	prepReportPath = "generated/incremental-prepare-report.json"
)

var modeFlag = "faithful"

type Options struct {
	root, raw, mode string
	workers, limit  int
	changed         stringFlag
	analyze         bool
	analyzeOut      string
}

type stringFlag []string

func (s *stringFlag) String() string     { return strings.Join(*s, ",") }
func (s *stringFlag) Set(v string) error { *s = append(*s, v); return nil }

// ---------- generic JSON helpers ----------

func asString(v any) string {
	switch x := v.(type) {
	case nil:
		return ""
	case string:
		return x
	case json.Number:
		return x.String()
	case bool:
		if x {
			return "true"
		}
		return "false"
	case float64:
		return strconv.FormatFloat(x, 'f', -1, 64)
	case int:
		return strconv.Itoa(x)
	case int64:
		return strconv.FormatInt(x, 10)
	case []any:
		parts := make([]string, 0, len(x))
		for _, it := range x {
			if s := asString(it); s != "" {
				parts = append(parts, s)
			}
		}
		return strings.Join(parts, ", ")
	case map[string]any:
		b, _ := json.Marshal(x)
		return string(b)
	default:
		return fmt.Sprint(x)
	}
}

func cleanText(s string) string {
	s = strings.ReplaceAll(s, "\r\n", "\n")
	s = strings.ReplaceAll(s, "\x00", "")
	return strings.TrimSpace(s)
}

func valString(v any) string { return cleanText(asString(v)) }

func isEmptyVal(v any) bool {
	if v == nil {
		return true
	}
	switch x := v.(type) {
	case string:
		return strings.TrimSpace(x) == ""
	case []any:
		return len(x) == 0
	case map[string]any:
		return len(x) == 0
	}
	return false
}

func humanize(k string) string {
	var b strings.Builder
	for i, r := range k {
		if i == 0 {
			b.WriteString(strings.ToUpper(string(r)))
		} else if r >= 'A' && r <= 'Z' {
			b.WriteByte(' ')
			b.WriteRune(r)
		} else if r == '_' {
			b.WriteByte(' ')
		} else {
			b.WriteRune(r)
		}
	}
	s := b.String()
	s = strings.ReplaceAll(s, " Id", " ID")
	s = strings.ReplaceAll(s, "Guid", "GUID")
	s = strings.ReplaceAll(s, "Url", "URL")
	if strings.HasSuffix(s, "Id") {
		s = strings.TrimSuffix(s, "Id") + "ID"
	}
	return s
}

func sortedKeys(m map[string]any) []string {
	ks := make([]string, 0, len(m))
	for k := range m {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	return ks
}

func firstNonEmpty(vals ...string) string {
	for _, v := range vals {
		if strings.TrimSpace(v) != "" {
			return v
		}
	}
	return ""
}

func mget(m map[string]any, key string) any {
	if m == nil {
		return nil
	}
	return m[key]
}

func mapAt(m map[string]any, key string) map[string]any {
	if m == nil {
		return nil
	}
	if v, ok := m[key].(map[string]any); ok {
		return v
	}
	return nil
}

func toStrings(v any) []string {
	out := []string{}
	add := func(s string) {
		s = cleanText(s)
		if s != "" {
			out = append(out, s)
		}
	}
	switch x := v.(type) {
	case nil:
	case string:
		add(x)
	case []any:
		for _, it := range x {
			switch y := it.(type) {
			case string:
				add(y)
			case map[string]any:
				if c := valString(y["content"]); c != "" {
					add(c)
					continue
				}
				add(asString(y))
			default:
				add(asString(y))
			}
		}
	default:
		add(asString(x))
	}
	return out
}

func uniq(in []string) []string {
	if len(in) == 0 {
		return nil
	}
	seen := make(map[string]bool, len(in))
	out := make([]string, 0, len(in))
	for _, s := range in {
		if s != "" && !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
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
	if out == "" {
		out = "item"
	}
	if len(out) > 90 {
		out = strings.Trim(out[:90], "-")
	}
	return out
}

func hashHex(s string, n int) string {
	h := sha1.Sum([]byte(s))
	full := hex.EncodeToString(h[:])
	if n > len(full) {
		n = len(full)
	}
	return full[:n]
}

func shortShard(s string) string {
	h := fnv.New32a()
	h.Write([]byte(s))
	return fmt.Sprintf("%02x", h.Sum32()&0xff)
}

// ---------- record extraction ----------

type mediaRow struct {
	T string `json:"t"`           // short label
	X string `json:"x"`           // full labelled metadata text
	A string `json:"a,omitempty"` // usage access
}

type Rec struct {
	Raw         map[string]any
	RID         string
	Unit        string
	Type        string
	Title       string
	Heading     string
	GUID        string
	RecordLink  string
	DataSource  string
	EDANURL     string
	Access      string
	LicenceName string
	LicenceURI  string
	LicenceCode string
	Sets        []string
	ObjectTypes []string
	Places      []string
	Dates       []string
	Names       []string
	Topics      []string
	Sci         string
	Media       []map[string]any
	MediaCount  int
	Sections    [][2]string
	FactText    string
	SearchText  string
	Mod         string
	TS          string
	Name        string // tracked name
	URL         string
	UnitName    string
	UnitSlug    string
	Template    string
	Ctx         map[string]any
	Search      map[string]any
}

func canonicalRID(r map[string]any) string {
	c := mapAt(r, "content")
	dnr := mapAt(c, "descriptiveNonRepeating")
	if v := valString(mget(dnr, "record_ID")); v != "" {
		return v
	}
	if v := valString(mget(c, "record_id")); v != "" {
		return v
	}
	if v := valString(mget(c, "id")); v != "" {
		return v
	}
	if u := valString(mget(r, "url")); u != "" {
		if i := strings.LastIndex(u, ":"); i >= 0 && i+1 < len(u) {
			return u[i+1:]
		}
	}
	return valString(mget(r, "id"))
}

func accessString(v any) string {
	switch x := v.(type) {
	case nil:
		return ""
	case string:
		return cleanText(x)
	case map[string]any:
		return firstNonEmpty(valString(x["access"]), valString(x["usage"]), valString(x["label"]))
	case []any:
		parts := []string{}
		for _, it := range x {
			if s := accessString(it); s != "" {
				parts = append(parts, s)
			}
		}
		return strings.Join(uniq(parts), "; ")
	}
	return cleanText(asString(v))
}

func mediaRows(dnr, content map[string]any) ([]map[string]any, int) {
	var list []any
	if om := mapAt(dnr, "online_media"); om != nil {
		if arr, ok := om["media"].([]any); ok {
			list = arr
		}
	}
	if list == nil {
		if arr, ok := content["online_media"].([]any); ok {
			list = arr
		}
	}
	rows := make([]map[string]any, 0, len(list))
	total := len(list)
	for _, it := range list {
		mm, ok := it.(map[string]any)
		if !ok {
			continue
		}
		lines := []string{}
		for _, k := range sortedKeys(mm) {
			v := mm[k]
			if isEmptyVal(v) {
				continue
			}
			lines = append(lines, humanize(k)+": "+valString(v))
		}
		summary := firstNonEmpty(valString(mm["id"]), valString(mm["idsId"]), valString(mm["guid"]), valString(mm["type"]))
		rows = append(rows, map[string]any{
			"t": summary,
			"x": strings.Join(lines, "\n"),
			"a": accessString(mm["usage"]),
		})
	}
	if om := mapAt(dnr, "online_media"); om != nil {
		if mc := valString(om["mediaCount"]); mc != "" {
			if n, err := strconv.Atoi(mc); err == nil && n > total {
				total = n
			}
		}
	}
	return rows, total
}

func entryLines(key string, v any) []string {
	lines := []string{}
	addEntry := func(it any) {
		switch e := it.(type) {
		case string:
			if s := cleanText(e); s != "" {
				lines = append(lines, s)
			}
		case map[string]any:
			label := valString(e["label"])
			content := valString(e["content"])
			idx := valString(e["indexedContent"])
			if content == "" && idx != "" {
				content = idx
			}
			if content == "" && label == "" {
				// preserve generic map
				content = valString(e)
			}
			line := content
			if label != "" && content != "" {
				line = label + ": " + content
			} else if label != "" {
				line = label
			}
			if idx != "" && idx != content {
				line += " [indexed: " + idx + "]"
			}
			// preserve any extra keys in the entry
			extra := []string{}
			for _, k := range sortedKeys(e) {
				if k == "label" || k == "content" || k == "indexedContent" || isEmptyVal(e[k]) {
					continue
				}
				extra = append(extra, humanize(k)+": "+valString(e[k]))
			}
			if len(extra) > 0 {
				line += " [" + strings.Join(extra, "; ") + "]"
			}
			if line != "" {
				lines = append(lines, line)
			}
		default:
			if s := valString(e); s != "" {
				lines = append(lines, s)
			}
		}
	}
	switch x := v.(type) {
	case []any:
		for _, it := range x {
			addEntry(it)
		}
	default:
		addEntry(x)
	}
	_ = key
	return lines
}

func freetextSections(ft map[string]any) ([][2]string, map[string][]string, map[string]map[string]any) {
	sections := [][2]string{}
	values := map[string][]string{}
	all := map[string]map[string]any{}
	if ft == nil {
		return sections, values, all
	}
	keys := sortedKeys(ft)
	preferred := []string{"name", "date", "place", "topic", "objectType", "setName", "identifier", "physicalDescription", "notes", "creditLine", "objectRights", "dataSource", "taxonomicName", "title", "unitdate", "creator", "culture", "language", "container", "prefercite", "userestrict", "accessrestrict", "sponsor", "abstract", "scopecontent", "subject"}
	order := map[string]int{}
	for i, k := range preferred {
		order[k] = i
	}
	sort.SliceStable(keys, func(i, j int) bool {
		oi, iok := order[keys[i]]
		oj, jok := order[keys[j]]
		if iok && jok {
			return oi < oj
		}
		if iok != jok {
			return iok
		}
		return keys[i] < keys[j]
	})
	for _, k := range keys {
		v := ft[k]
		lines := entryLines(k, v)
		if len(lines) == 0 {
			continue
		}
		values[k] = append(values[k], lines...)
		sections = append(sections, [2]string{humanize(k), strings.Join(lines, "\n")})
	}
	return sections, values, all
}

func extractLicence(access string) (name, uri, code string) {
	a := strings.TrimSpace(access)
	if a == "" {
		return "Licence not stated in record", "", ""
	}
	up := strings.ToUpper(a)
	if up == "CC0" || up == "CC0 1.0" || strings.Contains(up, "PUBLIC DOMAIN") {
		return "CC0 1.0 Universal (Public Domain Dedication)", "https://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0"
	}
	if strings.Contains(up, "CC BY") || strings.Contains(up, "CREATIVE COMMONS ATTRIBUTION") {
		return a, "https://creativecommons.org/licenses/by/4.0/", "CC-BY-4.0"
	}
	return a, "", a
}

func typeLabel(t string) string {
	switch t {
	case "edanmdm":
		return "Collection object record"
	case "ead_component":
		return "Archival component"
	case "ead_collection":
		return "Archival collection"
	default:
		return humanize(t)
	}
}

func unixTime(v any) string {
	s := valString(v)
	if s == "" {
		return ""
	}
	if n, err := strconv.ParseInt(s, 10, 64); err == nil && n > 0 {
		return time.Unix(n, 0).UTC().Format(time.RFC3339)
	}
	return s
}

func buildRec(r map[string]any, unitOverride string, mode string, unitNames map[string]string) (*Rec, error) {
	rid := canonicalRID(r)
	if rid == "" {
		return nil, fmt.Errorf("record missing identifier")
	}
	if strings.ContainsAny(rid, "/\\") {
		return nil, fmt.Errorf("unsafe record identifier %q", rid)
	}
	c := mapAt(r, "content")
	dnr := mapAt(c, "descriptiveNonRepeating")
	unit := strings.ToUpper(firstNonEmpty(valString(r["unitCode"]), valString(mget(c, "unit_code")), unitOverride))
	if unit == "" {
		unit = "UNKNOWN"
	}
	rtype := firstNonEmpty(valString(r["type"]), valString(mget(c, "type")), "record")
	title := cleanText(firstNonEmpty(
		valString(dnrTitle(dnr)),
		valString(mget(c, "title")),
		valString(mget(r, "title")),
		rid,
	))
	if title == "" {
		title = rid
	}
	guid := firstNonEmpty(valString(mget(dnr, "guid")), valString(mget(c, "guid")))
	recordLink := firstNonEmpty(valString(mget(dnr, "record_link")), valString(mget(c, "record_link")))
	access := firstNonEmpty(accessString(mget(dnr, "metadata_usage")), accessString(mget(c, "metadata_usage")), accessString(mget(r, "metadata_usage")))
	if access == "" {
		access = "not stated"
	}
	licName, licURI, licCode := extractLicence(access)
	edanURL := valString(r["url"])
	if edanURL == "" {
		edanURL = rtype + ":" + rid
	}
	srcURL := recordLink
	if srcURL == "" {
		srcURL = "https://collections.si.edu/search/detail/" + edanURL
	}
	ft := mapAt(c, "freetext")
	is := mapAt(c, "indexedStructured")
	ftSections, ftValues, _ := freetextSections(ft)

	collect := func(vals ...[]string) []string {
		out := []string{}
		for _, v := range vals {
			out = append(out, v...)
		}
		return uniq(out)
	}
	sets := collect(ftValues["setName"], ftValues["collection"], toStrings(mget(is, "setName")))
	wsRep := strings.NewReplacer("\r", " ", "\n", " ", "\t", " ")
	for i := range sets {
		sets[i] = wsRep.Replace(sets[i])
	}
	objectTypes := collect(ftValues["objectType"], toStrings(mget(is, "object_type")))
	places := collect(ftValues["place"], toStrings(mget(is, "place")))
	dates := collect(ftValues["date"], toStrings(mget(is, "date")))
	names := collect(ftValues["name"], toStrings(mget(is, "name")))
	topics := collect(ftValues["topic"], toStrings(mget(is, "topic")))
	sciVals := collect(ftValues["taxonomicName"], toStrings(mget(is, "scientific_name")), ftValues["scientificName"])
	sci := strings.Join(sciVals, "; ")

	dataSource := firstNonEmpty(
		valString(mget(dnr, "data_source")),
		firstNonEmptyList(ftValues["dataSource"]),
		firstNonEmptyList(ftValues["archival_repository"]),
		valString(mget(c, "archival_repository")),
		unitNames[unit],
		unit,
	)
	media, mediaCount := mediaRows(dnr, c)

	sections := [][2]string{}
	usedContent := map[string]bool{}
	if c != nil {
		for k := range c {
			usedContent[k] = true
		}
	}
	if dnr != nil {
		lines := []string{}
		add := func(label, val string) {
			val = cleanText(val)
			if val != "" {
				lines = append(lines, label+": "+val)
			}
		}
		add("Data source", dataSource)
		add("Institution code", unit)
		add("Record ID", rid)
		add("Record type", typeLabel(rtype)+" ("+rtype+")")
		add("EDAN identifier", edanURL)
		add("GUID", guid)
		add("Source record link", recordLink)
		add("Metadata rights", access)
		handled := map[string]bool{"title": true, "record_ID": true, "unit_code": true, "data_source": true, "record_link": true, "metadata_usage": true, "title_sort": true, "online_media": true, "guid": true}
		for _, k := range sortedKeys(dnr) {
			if handled[k] || isEmptyVal(dnr[k]) {
				continue
			}
			add(humanize(k), valString(dnr[k]))
		}
		if len(lines) > 0 {
			sections = append(sections, [2]string{"Record and source", strings.Join(lines, "\n")})
		}
		// title_sort explicitly preserved if present (it is metadata)
		if ts := valString(mget(dnr, "title_sort")); ts != "" {
			sections = append(sections, [2]string{"Sort title", ts})
		}
	}
	// Archive / non-edanmdm scalar fields preserved
	if rtype != "edanmdm" && c != nil {
		lines := []string{}
		preferred := []string{"id", "guid", "type", "level", "title", "record_id", "collection_id", "archival_repository", "containedIn", "filelocation", "language", "digital_assets_available", "record_link", "metadata_usage", "usage_flag", "boost"}
		seen := map[string]bool{}
		for _, k := range preferred {
			v, ok := c[k]
			if !ok || isEmptyVal(v) {
				continue
			}
			seen[k] = true
			if k == "title" || k == "record_id" || k == "guid" || k == "record_link" || k == "metadata_usage" || k == "archival_repository" {
				continue
			}
			lines = append(lines, humanize(k)+": "+formatComplex(v))
		}
		for _, k := range sortedKeys(c) {
			if seen[k] || k == "freetext" || k == "indexedStructured" || k == "descriptiveNonRepeating" || isEmptyVal(c[k]) {
				continue
			}
			lines = append(lines, humanize(k)+": "+formatComplex(c[k]))
		}
		if len(lines) > 0 {
			sections = append(sections, [2]string{"Archival record", strings.Join(lines, "\n")})
		}
	}
	if rtype == "edanmdm" && c != nil {
		// other top-level content fields if any
		lines := []string{}
		for _, k := range sortedKeys(c) {
			if k == "freetext" || k == "indexedStructured" || k == "descriptiveNonRepeating" || isEmptyVal(c[k]) {
				continue
			}
			lines = append(lines, humanize(k)+": "+formatComplex(c[k]))
		}
		if len(lines) > 0 {
			sections = append(sections, [2]string{"Additional content fields", strings.Join(lines, "\n")})
		}
	}
	// freetext groups
	sections = append(sections, ftSections...)
	// indexed structured
	if is != nil && len(is) > 0 {
		lines := []string{}
		for _, k := range sortedKeys(is) {
			v := is[k]
			if isEmptyVal(v) {
				continue
			}
			lines = append(lines, humanize(k)+": "+formatComplex(v))
		}
		if len(lines) > 0 {
			sections = append(sections, [2]string{"Indexed terms", strings.Join(lines, "\n")})
		}
	}
	// provenance metadata from top-level record
	topLines := []string{}
	addTop := func(label, val string) {
		if strings.TrimSpace(val) != "" {
			topLines = append(topLines, label+": "+val)
		}
	}
	addTop("EDAN internal ID", valString(r["id"]))
	addTop("Version", valString(r["version"]))
	addTop("Linked ID", valString(r["linkedId"]))
	addTop("Record hash", valString(r["hash"]))
	addTop("Document signature", valString(r["docSignature"]))
	addTop("Source timestamp", unixTime(r["timestamp"]))
	addTop("Source last updated", unixTime(r["lastTimeUpdated"]))
	if len(topLines) > 0 {
		sections = append(sections, [2]string{"Source provenance", strings.Join(topLines, "\n")})
	}

	// compact facts text for agent
	facts := []string{}
	for _, s := range sections {
		facts = append(facts, s[0]+"\n"+s[1])
	}
	factText := strings.Join(facts, "\n\n")

	// unique metadata for search text
	var allTextParts []string
	allTextParts = append(allTextParts, title, rid, sci)
	for _, s := range sections {
		if s[0] == "Source provenance" {
			continue
		}
		allTextParts = append(allTextParts, s[1])
	}
	searchText := strings.Join(allTextParts, "\n")
	if len(searchText) > 12000 {
		searchText = searchText[:12000]
	}

	uname := dataSource
	if uname == "" {
		uname = unit
	}
	uslug := slugify(unit)
	name := ""
	if mode == "agent" {
		name = "r/" + shortShard(rid) + "/" + rid
	} else {
		name = "object/" + slugify(unit) + "/" + rid
	}
	url := "/" + name
	tpl := "templates/record_edanmdm.html"
	if rtype != "edanmdm" {
		tpl = "templates/record_archival.html"
	}
	if mode == "agent" {
		tpl = "templates/record.html"
	}
	rec := &Rec{
		Raw: r, RID: rid, Unit: unit, Type: rtype, Title: title, Heading: title,
		GUID: guid, RecordLink: recordLink, DataSource: dataSource, EDANURL: edanURL,
		Access: access, LicenceName: licName, LicenceURI: licURI, LicenceCode: licCode,
		Sets: sets, ObjectTypes: objectTypes, Places: places, Dates: dates, Names: names, Topics: topics, Sci: sci,
		Media: media, MediaCount: mediaCount, Sections: sections, FactText: factText, SearchText: searchText,
		Mod: unixTime(r["lastTimeUpdated"]), TS: unixTime(r["timestamp"]),
		Name: name, URL: url, UnitName: uname, UnitSlug: uslug, Template: tpl,
	}
	meta := fmt.Sprintf("%s · %s · %s", typeLabel(rtype), uname, title)
	if sci != "" {
		meta += " · " + sci
	}
	// trimmed strings for meta
	if len(meta) > 300 {
		meta = meta[:300]
	}
	lic := map[string]any{"name": licName, "uri": licURI, "code": licCode, "access": access}
	base := map[string]any{
		"id": name, "rid": rid, "url": url, "t": title, "heading": title, "u": unit, "un": uname,
		"ty": rtype, "tyl": typeLabel(rtype), "m": meta, "src": srcURL, "edan": edanURL, "guid": guid,
		"ds": dataSource, "acc": access, "lic": lic, "sets": sets, "ot": objectTypes, "media": media, "mc": mediaCount,
		"unit_url": "/" + instPrefix(mode) + "/" + uslug,
		"mod":      rec.Mod,
	}
	if mode == "agent" {
		base["x"] = factText
		rec.Ctx = base
	} else {
		base["sections"] = sections
		base["places"] = places
		base["topics"] = topics
		rec.Ctx = base
	}
	// search row
	if mode == "agent" {
		subParts := []string{}
		if len(names) > 0 {
			subParts = append(subParts, strings.Join(names, "; "))
		}
		if len(dates) > 0 {
			subParts = append(subParts, strings.Join(dates, "; "))
		}
		if len(places) > 0 {
			subParts = append(subParts, strings.Join(places, "; "))
		}
		if len(sets) > 0 {
			subParts = append(subParts, strings.Join(sets, "; "))
		}
		sub := strings.Join(subParts, " · ")
		if len(sub) > 500 {
			sub = sub[:500]
		}
		rec.Search = map[string]any{
			"id": name, "url": url, "u": unit, "ty": rtype, "t": title, "sub": sub, "text": searchText,
			"ot": objectTypes, "sets": sets, "places": places, "topics": topics, "dates": dates, "names": names, "pu": unit,
		}
	} else {
		rec.Search = map[string]any{
			"id": name, "url": url, "u": unit, "ty": rtype, "t": title, "ds": dataSource,
			"ot": joinCap(objectTypes, 8), "sets": joinCap(sets, 8), "places": joinCap(places, 6),
			"dates": joinCap(dates, 6), "names": joinCap(names, 8), "sci": sci, "topics": joinCap(topics, 8),
			"text": searchText, "otu": objectTypes, "setu": sets, "placeu": places, "topicu": topics,
		}
	}
	return rec, nil
}

func dnrTitle(dnr map[string]any) any {
	if dnr == nil {
		return nil
	}
	t := dnr["title"]
	if m, ok := t.(map[string]any); ok {
		return m["content"]
	}
	return t
}

func firstNonEmptyList(v []string) string {
	for _, s := range v {
		if strings.TrimSpace(s) != "" {
			return s
		}
	}
	return ""
}

func joinCap(v []string, n int) string {
	if len(v) > n {
		v = v[:n]
	}
	return strings.Join(v, "; ")
}

func formatComplex(v any) string {
	switch x := v.(type) {
	case nil:
		return ""
	case string:
		return cleanText(x)
	case []any:
		parts := make([]string, 0, len(x))
		for _, it := range x {
			s := formatComplex(it)
			if s != "" {
				parts = append(parts, s)
			}
		}
		return strings.Join(parts, "; ")
	case map[string]any:
		// preserve label/content convention for readable metadata
		if _, ok := x["content"]; ok {
			return cleanText(entryLine(x))
		}
		lines := []string{}
		for _, k := range sortedKeys(x) {
			if isEmptyVal(x[k]) {
				continue
			}
			lines = append(lines, humanize(k)+": "+formatComplex(x[k]))
		}
		return strings.Join(lines, "; ")
	default:
		return cleanText(asString(v))
	}
}

func entryLine(e map[string]any) string {
	label := valString(e["label"])
	content := valString(e["content"])
	idx := valString(e["indexedContent"])
	line := content
	if label != "" && content != "" {
		line = label + ": " + content
	} else if label != "" {
		line = label
	}
	if idx != "" && idx != content {
		line += " [indexed: " + idx + "]"
	}
	for _, k := range sortedKeys(e) {
		if k == "label" || k == "content" || k == "indexedContent" || isEmptyVal(e[k]) {
			continue
		}
		line += " [" + humanize(k) + ": " + formatComplex(e[k]) + "]"
	}
	return line
}

// ---------- raw iteration ----------

type rawFile struct {
	path string
	unit string
}

func listRawFiles(rawRoot string) ([]rawFile, error) {
	entries, err := os.ReadDir(rawRoot)
	if err != nil {
		return nil, err
	}
	files := []rawFile{}
	for _, e := range entries {
		if !e.IsDir() || e.Name() == "" {
			continue
		}
		// support raw root pointing at .../edan or .../raw
		dir := filepath.Join(rawRoot, e.Name())
		subEntries, err := os.ReadDir(dir)
		if err != nil {
			continue
		}
		hasTxt := false
		for _, se := range subEntries {
			if !se.IsDir() && strings.HasSuffix(se.Name(), ".txt") {
				hasTxt = true
				break
			}
		}
		if !hasTxt {
			continue
		}
		for _, se := range subEntries {
			if se.IsDir() || !strings.HasSuffix(se.Name(), ".txt") || se.Name() == "index.txt" {
				continue
			}
			files = append(files, rawFile{path: filepath.Join(dir, se.Name()), unit: strings.ToUpper(e.Name())})
		}
	}
	if len(files) == 0 {
		// maybe rawRoot is metadata/edan itself
		for _, e := range entries {
			if !e.IsDir() {
				continue
			}
			dir := filepath.Join(rawRoot, e.Name())
			subEntries, err := os.ReadDir(dir)
			if err != nil {
				continue
			}
			for _, se := range subEntries {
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

func iterFile(path string, fn func(rec map[string]any) error) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 256*1024), 32*1024*1024)
	for sc.Scan() {
		line := bytes.TrimSpace(sc.Bytes())
		if len(line) == 0 {
			continue
		}
		var rec map[string]any
		dec := json.NewDecoder(bytes.NewReader(line))
		dec.UseNumber()
		if err := dec.Decode(&rec); err != nil {
			return err
		}
		if err := fn(rec); err != nil {
			return err
		}
	}
	return sc.Err()
}

func iterFileLines(path string, fn func(rec map[string]any, line int) error) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 256*1024), 32*1024*1024)
	lineNo := 0
	for sc.Scan() {
		lineNo++
		line := bytes.TrimSpace(sc.Bytes())
		if len(line) == 0 {
			continue
		}
		var rec map[string]any
		dec := json.NewDecoder(bytes.NewReader(line))
		dec.UseNumber()
		if err := dec.Decode(&rec); err != nil {
			return err
		}
		if err := fn(rec, lineNo); err != nil {
			return err
		}
	}
	return sc.Err()
}

// ---------- stats ----------

type UnitStats struct {
	Count       int            `json:"count"`
	Types       map[string]int `json:"types"`
	ObjTypes    map[string]int `json:"object_types"`
	Sources     map[string]int `json:"sources"`
	Collections map[string]int `json:"collections"`
}

type dupInfo struct {
	Unit     string `json:"unit,omitempty"`
	Count    int    `json:"count"`
	HasMedia bool   `json:"has_media,omitempty"`
}

type Stats struct {
	Total       int                   `json:"total"`
	Units       map[string]*UnitStats `json:"units"`
	Types       map[string]int        `json:"types"`
	ObjTypes    map[string]int        `json:"object_types"`
	Collections map[string]int        `json:"collections"`
	Duplicates  int                   `json:"duplicates"`
}

func newStats() *Stats {
	return &Stats{Units: map[string]*UnitStats{}, Types: map[string]int{}, ObjTypes: map[string]int{}, Collections: map[string]int{}}
}

func newUnitStats() *UnitStats {
	return &UnitStats{Types: map[string]int{}, ObjTypes: map[string]int{}, Sources: map[string]int{}, Collections: map[string]int{}}
}

func addMap(m map[string]int, k string) {
	k = cleanText(k)
	if k == "" {
		k = "(unspecified)"
	}
	if len(k) > 180 {
		k = k[:180]
	}
	m[k]++
}

func (st *Stats) add(rec *Rec) {
	st.Total++
	st.Types[rec.Type]++
	addMapSlice(st.ObjTypes, rec.ObjectTypes)
	addMapSlice(st.Collections, rec.Sets)
	us := st.Units[rec.Unit]
	if us == nil {
		us = newUnitStats()
		st.Units[rec.Unit] = us
	}
	us.Count++
	us.Types[rec.Type]++
	addMapSlice(us.ObjTypes, rec.ObjectTypes)
	addMap(us.Sources, rec.DataSource)
	addMapSlice(us.Collections, rec.Sets)
}

func (st *Stats) remove(rec *Rec) {
	if st.Total > 0 {
		st.Total--
	}
	dec := func(m map[string]int, k string) {
		k = cleanText(k)
		if k == "" {
			k = "(unspecified)"
		}
		if len(k) > 180 {
			k = k[:180]
		}
		m[k]--
		if m[k] <= 0 {
			delete(m, k)
		}
	}
	dec(st.Types, rec.Type)
	decSlice := func(m map[string]int, vals []string) {
		if len(vals) == 0 {
			dec(m, "")
			return
		}
		seen := map[string]bool{}
		for _, v := range vals {
			k := cleanText(v)
			if k == "" || seen[k] {
				continue
			}
			seen[k] = true
			dec(m, k)
		}
	}
	decSlice(st.ObjTypes, rec.ObjectTypes)
	decSlice(st.Collections, rec.Sets)
	if us := st.Units[rec.Unit]; us != nil {
		us.Count--
		dec(us.Types, rec.Type)
		for _, v := range rec.ObjectTypes {
			dec(us.ObjTypes, v)
		}
		dec(us.Sources, rec.DataSource)
		for _, v := range rec.Sets {
			dec(us.Collections, v)
		}
		if us.Count <= 0 {
			delete(st.Units, rec.Unit)
		}
	}
}

func (st *Stats) removeUnit(unit string) {
	if st.Total > 0 {
		st.Total--
	}
	if us := st.Units[unit]; us != nil {
		us.Count--
		if us.Count <= 0 {
			delete(st.Units, unit)
		}
	}
}

func addMapSlice(m map[string]int, vals []string) {
	if len(vals) == 0 {
		addMap(m, "")
		return
	}
	seen := map[string]bool{}
	for _, v := range vals {
		k := cleanText(v)
		if k == "" {
			continue
		}
		if len(k) > 180 {
			k = k[:180]
		}
		if !seen[k] {
			seen[k] = true
			m[k]++
		}
	}
}

func (st *Stats) merge(o *Stats) {
	if o == nil {
		return
	}
	st.Total += o.Total
	mergeMap := func(dst, src map[string]int) {
		for k, v := range src {
			dst[k] += v
		}
	}
	mergeMap(st.Types, o.Types)
	mergeMap(st.ObjTypes, o.ObjTypes)
	mergeMap(st.Collections, o.Collections)
	for code, ous := range o.Units {
		us := st.Units[code]
		if us == nil {
			us = newUnitStats()
			st.Units[code] = us
		}
		us.Count += ous.Count
		mergeMap(us.Types, ous.Types)
		mergeMap(us.ObjTypes, ous.ObjTypes)
		mergeMap(us.Sources, ous.Sources)
		mergeMap(us.Collections, ous.Collections)
	}
}

// ---------- main preparation ----------

func contextPath(root, name string) string {
	return filepath.Join(root, ctxPrefix, name+".json")
}

func unitNameMap(root string) map[string]string {
	out := map[string]string{}
	// optional manual overrides from generated/unit-names.json
	if b, err := os.ReadFile(filepath.Join(root, "generated", "unit-names.json")); err == nil {
		_ = json.Unmarshal(b, &out)
	}
	return out
}

func writeJSON(path string, v any) error {
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		return err
	}
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	tmp := path + ".tmp-" + strconv.Itoa(os.Getpid())
	if err := os.WriteFile(tmp, b, 0644); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

func normalizePageCtx(ctx map[string]any) {
	if ctx == nil {
		return
	}
	if _, ok := ctx["t"]; !ok {
		ctx["t"] = ""
	}
	if _, ok := ctx["m"]; !ok {
		ctx["m"] = ""
	}
	if _, ok := ctx["heading"]; !ok {
		ctx["heading"] = ""
	}
	if _, ok := ctx["url"]; !ok {
		ctx["url"] = "/"
	}
}

func instPrefix(mode string) string {
	if mode == "agent" {
		return "u"
	}
	return "institutions"
}

// build of fixed base pages (written at end of full run and on incremental stat changes)
func basePageContexts(mode string, st *Stats, unitNames map[string]string) map[string]map[string]any {
	pages := map[string]map[string]any{}
	// site summary
	typeCounts := []map[string]any{}
	maxType := 0
	for _, v := range st.Types {
		if v > maxType {
			maxType = v
		}
	}
	if maxType < 1 {
		maxType = 1
	}
	for _, k := range sortedIntKeys(st.Types) {
		typeCounts = append(typeCounts, map[string]any{"key": k, "label": typeLabel(k), "count": st.Types[k], "pct": int(float64(st.Types[k])*100.0/float64(maxType) + 0.5)})
	}
	units := []map[string]any{}
	for code, us := range st.Units {
		un := unitNames[code]
		if un == "" {
			un = topKey(us.Sources)
		}
		if un == "" {
			un = code
		}
		units = append(units, map[string]any{
			"code": code, "name": un, "slug": slugify(code), "count": us.Count,
			"types": us.Types,
			"url":   "/" + instPrefix(mode) + "/" + slugify(code),
		})
	}
	sort.Slice(units, func(i, j int) bool {
		ci := units[i]["count"].(int)
		cj := units[j]["count"].(int)
		if ci != cj {
			return ci > cj
		}
		return units[i]["code"].(string) < units[j]["code"].(string)
	})
	topUnits := units
	if len(topUnits) > 16 {
		topUnits = topUnits[:16]
	}
	site := map[string]any{
		"mode": mode, "version": "Nift " + niftVersion, "total": st.Total, "units": len(st.Units),
		"types": typeCounts, "top_units": topUnits, "collections": len(st.Collections),
	}
	pages["index"] = site
	pages[instPrefix(mode)] = map[string]any{"mode": mode, "units": units, "unit_count": len(units), "total": st.Total}
	pages["search"] = map[string]any{"mode": mode, "total": st.Total}
	pages["about"] = map[string]any{"mode": mode, "total": st.Total, "units": len(st.Units), "version": "Nift " + niftVersion}
	pages["rights"] = map[string]any{"mode": mode, "total": st.Total}
	pages["licences"] = pages["rights"]
	pages["developers"] = map[string]any{"mode": mode, "total": st.Total, "version": "Nift " + niftVersion}
	for _, code := range sortedUnitCodes(st.Units) {
		us := st.Units[code]
		un := unitNames[code]
		if un == "" {
			un = topKey(us.Sources)
		}
		if un == "" {
			un = code
		}
		colls := topCounts(us.Collections, 40)
		if mode != "agent" {
			for _, c := range colls {
				nm, _ := c["value"].(string)
				slug := slugify(nm)
				if len(slug) > 70 {
					slug = slug[:70]
				}
				c["url"] = "/collections/" + slugify(code) + "/" + slug + "-" + hashHex(code+"\x00"+nm, 10)
			}
		}
		ots := topCounts(us.ObjTypes, 30)
		pages[instPrefix(mode)+"/"+slugify(code)] = map[string]any{
			"mode": mode, "code": code, "name": un, "slug": slugify(code), "count": us.Count,
			"objtype_count": len(ots),
			"types":         typeCountsMap(us.Types), "object_types": ots,
			"sources": topCounts(us.Sources, 10), "collections": colls,
			"places": []map[string]any{}, "topics": []map[string]any{},
		}
	}
	return pages
}

func typeCountsMap(m map[string]int) []map[string]any {
	out := []map[string]any{}
	for _, k := range sortedIntKeys(m) {
		out = append(out, map[string]any{"key": k, "label": typeLabel(k), "count": m[k]})
	}
	return out
}

func topCounts(m map[string]int, n int) []map[string]any {
	type kv struct {
		k string
		v int
	}
	arr := make([]kv, 0, len(m))
	for k, v := range m {
		arr = append(arr, kv{k, v})
	}
	sort.Slice(arr, func(i, j int) bool {
		if arr[i].v != arr[j].v {
			return arr[i].v > arr[j].v
		}
		return arr[i].k < arr[j].k
	})
	if len(arr) > n {
		arr = arr[:n]
	}
	out := make([]map[string]any, 0, len(arr))
	for _, x := range arr {
		out = append(out, map[string]any{"value": x.k, "count": x.v})
	}
	return out
}

func topKey(m map[string]int) string {
	var best string
	bv := -1
	for k, v := range m {
		if v > bv || (v == bv && k < best) {
			best, bv = k, v
		}
	}
	return best
}

func sortedIntKeys(m map[string]int) []string {
	ks := make([]string, 0, len(m))
	for k := range m {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	return ks
}

func sortedUnitCodes(m map[string]*UnitStats) []string {
	ks := make([]string, 0, len(m))
	for k := range m {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	return ks
}

// collection pages for faithful mode
func collectionPages(mode string, st *Stats, unitNames map[string]string) map[string]map[string]any {
	out := map[string]map[string]any{}
	if mode == "agent" {
		return out
	}
	type ck struct{ unit, name string }
	seen := map[ck]bool{}
	for code, us := range st.Units {
		for name, count := range us.Collections {
			if name == "" || name == "(unspecified)" || count <= 0 {
				continue
			}
			key := ck{code, name}
			if seen[key] {
				continue
			}
			seen[key] = true
			slug := slugify(name)
			if len(slug) > 70 {
				slug = slug[:70]
			}
			page := "collections/" + slugify(code) + "/" + slug + "-" + hashHex(code+"\x00"+name, 10)
			out[page] = map[string]any{
				"mode": mode, "unit": code, "unit_name": unitNameFor(code, unitNames, us), "unit_slug": slugify(code),
				"name": name, "count": count, "slug": slug, "search": "/search?coll=" + name,
			}
		}
	}
	return out
}

func unitNameFor(code string, names map[string]string, us *UnitStats) string {
	if n := names[code]; n != "" {
		return n
	}
	if us != nil {
		if top := topKey(us.Sources); top != "" {
			return top
		}
	}
	return code
}

type parsedChunk struct {
	seq  int
	recs []*Rec
	err  error
}

func processRecords(records []map[string]any, unit string, mode string, unitNames map[string]string) []*Rec {
	out := make([]*Rec, 0, len(records))
	for _, r := range records {
		rec, err := buildRec(r, unit, mode, unitNames)
		if err != nil {
			continue
		}
		out = append(out, rec)
	}
	return out
}

func prepareFull(root, rawRoot, mode string, workers, limit int) error {
	t0 := time.Now()
	files, err := listRawFiles(rawRoot)
	if err != nil {
		return err
	}
	if len(files) == 0 {
		return fmt.Errorf("no raw files under %s", rawRoot)
	}
	unitNames := unitNameMap(root)
	// duplicate skip map (rid -> canonical unit) written by analysis
	dupSkipUnit := map[string]string{}
	if b, err := os.ReadFile(filepath.Join(root, "generated", "duplicate-canonical.json")); err == nil {
		_ = json.Unmarshal(b, &dupSkipUnit)
	}
	// skip occurrences that are duplicates: key rid + "\x00" + unit -> skip if canonical differs
	skipSet := map[string]bool{}
	if b, err := os.ReadFile(filepath.Join(root, "generated", "duplicate-skip.json")); err == nil {
		_ = json.Unmarshal(b, &skipSet)
	}
	_ = dupSkipUnit
	for _, d := range []string{ctxPrefix, routesDir, searchDir, ".nift", "generated"} {
		if err := os.MkdirAll(filepath.Join(root, d), 0755); err != nil {
			return err
		}
	}
	// prepare output files
	trackedPath := filepath.Join(root, ".nift", "tracked.json")
	trackedTmp := trackedPath + ".tmp"
	tf, err := os.Create(trackedTmp)
	if err != nil {
		return err
	}
	tw := bufio.NewWriterSize(tf, 1<<20)
	tw.WriteString("{\"tracked\":[\n")
	firstTracked := true
	writeTracked := func(name, title, tpl string) error {
		line, _ := json.Marshal(map[string]any{"name": name, "title": "", "template": tpl})
		if !firstTracked {
			if _, err := tw.WriteString(",\n"); err != nil {
				return err
			}
		}
		firstTracked = false
		_, err := tw.Write(line)
		return err
	}
	// route shards per unit
	routeWriters := map[string]*bufio.Writer{}
	routeFiles := map[string]*os.File{}
	for _, f := range files {
		if _, ok := routeWriters[f.unit]; ok {
			continue
		}
		p := filepath.Join(root, routesDir, slugify(f.unit)+".jsonl")
		rf, err := os.Create(p)
		if err != nil {
			return err
		}
		routeFiles[f.unit] = rf
		routeWriters[f.unit] = bufio.NewWriterSize(rf, 1<<20)
	}
	// search source shards per unit, gzip-compressed by one writer goroutine per unit
	type searchSink struct {
		ch   chan []byte
		done chan error
	}
	searchSinks := map[string]*searchSink{}

	workersN := workers
	if workersN <= 0 {
		workersN = runtime.NumCPU()
	}
	if workersN > 32 {
		workersN = 32
	}
	if workersN < 1 {
		workersN = 1
	}
	if mode == "agent" {
		for i := 0; i < 256; i++ {
			_ = os.MkdirAll(filepath.Join(root, ctxPrefix, "r", fmt.Sprintf("%02x", i)), 0755)
		}
	} else {
		seenUnits := map[string]bool{}
		for _, f := range files {
			u := slugify(f.unit)
			if seenUnits[u] {
				continue
			}
			seenUnits[u] = true
			_ = os.MkdirAll(filepath.Join(root, ctxPrefix, "object", u), 0755)
		}
		_ = os.MkdirAll(filepath.Join(root, ctxPrefix, "object"), 0755)
	}
	type fileJob struct {
		seq int
		f   rawFile
	}
	type unitBuffers struct {
		routes bytes.Buffer
		search bytes.Buffer
	}
	type fileResult struct {
		seq          int
		tracked      []byte
		routesByUnit map[string][]byte
		searchByUnit map[string][]byte
		records      int
		skipped      int
		stats        *Stats
		err          error
	}
	fileCh := make(chan fileJob, len(files))
	for i, f := range files {
		fileCh <- fileJob{seq: i + 1, f: f}
	}
	close(fileCh)
	resCh := make(chan fileResult, workersN*2)
	var parseWg sync.WaitGroup
	for w := 0; w < workersN; w++ {
		parseWg.Add(1)
		go func() {
			defer parseWg.Done()
			for job := range fileCh {
				f := job.f
				base := filepath.Base(f.path)
				var tb bytes.Buffer
				byUnit := map[string]*unitBuffers{}
				stLocal := newStats()
				batch := make([]map[string]any, 0, 800)
				batchLines := make([]int, 0, 800)
				records, skipped := 0, 0
				var procErr error
				flush := func() {
					if procErr != nil || len(batch) == 0 {
						batch = batch[:0]
						batchLines = batchLines[:0]
						return
					}
					for i, rr := range batch {
						rid := canonicalRID(rr)
						if rid == "" {
							skipped++
							continue
						}
						key := rid + "\x00" + f.unit + "\x00" + base + "\x00" + strconv.Itoa(batchLines[i])
						if len(skipSet) > 0 && skipSet[key] {
							skipped++
							continue
						}
						rec, err := buildRec(rr, f.unit, mode, unitNames)
						if err != nil {
							skipped++
							continue
						}
						cb, err := json.Marshal(rec.Ctx)
						if err != nil {
							procErr = err
							return
						}
						cp := contextPath(root, rec.Name)
						if err := os.WriteFile(cp, cb, 0644); err != nil {
							procErr = err
							return
						}
						tline, _ := json.Marshal(map[string]any{"name": rec.Name, "title": "", "template": rec.Template})
						tb.Write(tline)
						tb.WriteByte('\n')
						ub := byUnit[rec.Unit]
						if ub == nil {
							ub = &unitBuffers{}
							byUnit[rec.Unit] = ub
						}
						rline, _ := json.Marshal(map[string]any{"id": rec.Name, "url": rec.URL, "unit": rec.Unit, "family": "record", "title": rec.Title})
						ub.routes.Write(rline)
						ub.routes.WriteByte('\n')
						sline, _ := json.Marshal(rec.Search)
						ub.search.Write(sline)
						ub.search.WriteByte('\n')
						stLocal.add(rec)
						records++
					}
					batch = batch[:0]
					batchLines = batchLines[:0]
				}
				err := iterFileLines(f.path, func(r map[string]any, line int) error {
					if procErr != nil {
						return procErr
					}
					batch = append(batch, r)
					batchLines = append(batchLines, line)
					if len(batch) >= 800 {
						flush()
					}
					return nil
				})
				if err == nil && procErr == nil {
					flush()
				}
				if procErr != nil {
					err = procErr
				}
				rbMap := make(map[string][]byte, len(byUnit))
				sbMap := make(map[string][]byte, len(byUnit))
				for u, ub := range byUnit {
					rbMap[u] = ub.routes.Bytes()
					sbMap[u] = ub.search.Bytes()
				}
				resCh <- fileResult{seq: job.seq, tracked: tb.Bytes(), routesByUnit: rbMap, searchByUnit: sbMap, records: records, skipped: skipped, stats: stLocal, err: err}
			}
		}()
	}
	go func() { parseWg.Wait(); close(resCh) }()

	openSearch := func(unit string) error {
		if _, ok := searchSinks[unit]; ok {
			return nil
		}
		p := filepath.Join(root, searchDir, slugify(unit)+".jsonl.gz")
		f, err := os.Create(p)
		if err != nil {
			return err
		}
		_ = os.Remove(filepath.Join(root, searchDir, slugify(unit)+".jsonl"))
		sink := &searchSink{ch: make(chan []byte, 16), done: make(chan error, 1)}
		go func() {
			gz, err := gzip.NewWriterLevel(f, gzip.BestSpeed)
			if err != nil {
				for range sink.ch {
				}
				sink.done <- err
				f.Close()
				return
			}
			var werr error
			for b := range sink.ch {
				if werr != nil {
					continue
				}
				if _, err := gz.Write(b); err != nil {
					werr = err
				}
			}
			if werr == nil {
				werr = gz.Close()
			} else {
				_ = gz.Close()
			}
			if cerr := f.Close(); werr == nil {
				werr = cerr
			}
			sink.done <- werr
		}()
		searchSinks[unit] = sink
		return nil
	}
	st := newStats()
	pending := map[int]fileResult{}
	nextSeq := 1
	prepared := 0
	skippedDups := 0
	skippedInvalid := 0
	for ch := range resCh {
		if ch.err != nil {
			return ch.err
		}
		pending[ch.seq] = ch
		for {
			cur, ok := pending[nextSeq]
			if !ok {
				break
			}
			delete(pending, nextSeq)
			if len(cur.tracked) > 0 {
				for unit, rbytes := range cur.routesByUnit {
					if err := openSearch(unit); err != nil {
						return err
					}
					if sbytes := cur.searchByUnit[unit]; len(sbytes) > 0 {
						searchSinks[unit].ch <- sbytes
					}
					rw := routeWriters[unit]
					if rw == nil {
						p := filepath.Join(root, routesDir, slugify(unit)+".jsonl")
						rf, err := os.Create(p)
						if err != nil {
							return err
						}
						routeFiles[unit] = rf
						rw = bufio.NewWriterSize(rf, 1<<20)
						routeWriters[unit] = rw
					}
					rw.Write(rbytes)
				}
				for unit, sbytes := range cur.searchByUnit {
					if _, ok := cur.routesByUnit[unit]; ok {
						continue
					}
					if err := openSearch(unit); err != nil {
						return err
					}
					if len(sbytes) > 0 {
						searchSinks[unit].ch <- sbytes
					}
				}
				lines := bytes.Split(bytes.TrimRight(cur.tracked, "\n"), []byte("\n"))
				for _, line := range lines {
					if len(line) == 0 {
						continue
					}
					if !firstTracked {
						if _, err := tw.WriteString(",\n"); err != nil {
							return err
						}
					}
					firstTracked = false
					if _, err := tw.Write(line); err != nil {
						return err
					}
				}
			}
			prepared += cur.records
			skippedDups += cur.skipped
			if cur.stats != nil {
				st.merge(cur.stats)
			}
			if prepared > 0 && prepared/250000 != (prepared-cur.records)/250000 {
				fmt.Fprintf(os.Stderr, "prepared %d records...\n", prepared)
			}
			nextSeq++
		}
	}
	// finish unit shards
	for u, w := range routeWriters {
		if err := w.Flush(); err != nil {
			return err
		}
		if err := routeFiles[u].Close(); err != nil {
			return err
		}
	}
	for _, sink := range searchSinks {
		close(sink.ch)
	}
	for _, sink := range searchSinks {
		if err := <-sink.done; err != nil {
			return err
		}
	}
	// write stats and base pages
	if err := os.MkdirAll(filepath.Join(root, "generated"), 0755); err != nil {
		return err
	}
	if err := writeJSON(filepath.Join(root, statsPath), st); err != nil {
		return err
	}
	// unit names file for subsequent incremental runs
	namesOut := map[string]string{}
	for code, us := range st.Units {
		namesOut[code] = unitNameFor(code, unitNames, us)
	}
	_ = writeJSON(filepath.Join(root, "generated", "unit-names.json"), namesOut)

	base := basePageContexts(mode, st, namesOut)
	ip := instPrefix(mode)
	baseTemplates := map[string]string{
		"index": "templates/home.html", ip: "templates/institutions.html",
		"search": "templates/search.html", "about": "templates/about.html",
		"rights": "templates/rights.html", "licences": "templates/rights.html",
		"developers": "templates/developers.html",
	}
	baseURLs := map[string]string{
		"index": "/", ip: "/" + ip, "search": "/search",
		"about": "/about", "rights": "/rights", "licences": "/licences", "developers": "/developers",
	}
	writeBase := func(name string, ctx map[string]any, tpl, url string) error {
		if err := writeJSON(contextPath(root, name), ctx); err != nil {
			return err
		}
		if err := writeTracked(name, "", tpl); err != nil {
			return err
		}
		rline, _ := json.Marshal(map[string]any{"id": name, "url": url, "unit": "PAGES", "family": "page", "title": ""})
		if err := os.MkdirAll(filepath.Join(root, routesDir), 0755); err != nil {
			return err
		}
		p := filepath.Join(root, routesDir, "pages.jsonl")
		rf, err := os.OpenFile(p, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
		if err != nil {
			return err
		}
		// pages are rewritten at end; for full run truncate first? handled below
		_ = rf.Close()
		_ = rline
		return nil
	}
	// truncate pages routes file
	pagesRoutes := filepath.Join(root, routesDir, "pages.jsonl")
	_ = os.Remove(pagesRoutes)
	pf, err := os.Create(pagesRoutes)
	if err != nil {
		return err
	}
	pw := bufio.NewWriterSize(pf, 1<<20)
	writeBase = func(name string, ctx map[string]any, tpl, url string) error {
		normalizePageCtx(ctx)
		if err := writeJSON(contextPath(root, name), ctx); err != nil {
			return err
		}
		tname := name
		routeID := name
		if name == "index" {
			tname = "/"
			routeID = "/"
		}
		if err := writeTracked(tname, "", tpl); err != nil {
			return err
		}
		rline, _ := json.Marshal(map[string]any{"id": routeID, "url": url, "unit": "PAGES", "family": "page", "title": ""})
		pw.Write(rline)
		pw.WriteByte('\n')
		return nil
	}
	for _, name := range []string{"index", ip, "search", "about", "rights", "licences", "developers"} {
		ctx := base[name]
		if ctx == nil {
			continue
		}
		ctx["heading"] = map[string]string{
			"index": "Smithsonian Open Access collections", ip: "Institutions and units",
			"search": "Search the collections", "about": "About this experiment",
			"rights": "Data, rights and attribution", "licences": "Data, rights and attribution",
			"developers": "Developers and data",
		}[name]
		ctx["url"] = baseURLs[name]
		tpl := baseTemplates[name]
		if err := writeBase(name, ctx, tpl, baseURLs[name]); err != nil {
			return err
		}
	}
	baseNames := make([]string, 0, len(base))
	for name := range base {
		baseNames = append(baseNames, name)
	}
	sort.Strings(baseNames)
	for _, name := range baseNames {
		ctx := base[name]
		if strings.HasPrefix(name, ip+"/") {
			ctx["heading"] = ctx["name"]
			ctx["url"] = "/" + name
			if err := writeBase(name, ctx, "templates/institution.html", "/"+name); err != nil {
				return err
			}
		}
	}
	coll := collectionPages(mode, st, namesOut)
	collNames := make([]string, 0, len(coll))
	for name := range coll {
		collNames = append(collNames, name)
	}
	sort.Strings(collNames)
	for _, name := range collNames {
		ctx := coll[name]
		ctx["heading"] = ctx["name"]
		ctx["url"] = "/" + name
		if err := writeBase(name, ctx, "templates/collection.html", "/"+name); err != nil {
			return err
		}
	}
	if err := pw.Flush(); err != nil {
		return err
	}
	if err := pf.Close(); err != nil {
		return err
	}
	tw.WriteString("\n]}\n")
	if err := tw.Flush(); err != nil {
		return err
	}
	if err := tf.Close(); err != nil {
		return err
	}
	if err := os.Rename(trackedTmp, trackedPath); err != nil {
		return err
	}
	// remove routes/search files from units that had no records (all files skipped / limit)
	report := map[string]any{
		"engine": "go", "mode": mode, "version": niftVersion, "seconds": round3(time.Since(t0).Seconds()),
		"records": prepared, "routes": prepared + len(base) + len(coll), "units": len(st.Units),
		"types": st.Types, "skipped_duplicates": skippedDups, "skipped_invalid": skippedInvalid,
		"collections_indexed": len(st.Collections), "collection_pages": len(coll),
		"raw": rawRoot, "limit": limit, "workers": workersN,
	}
	_ = writeJSON(filepath.Join(root, "generated", "prepare-report.json"), report)
	_ = writeJSON(filepath.Join(root, "generated", "prepare-meta.json"), map[string]any{
		"generated": time.Now().UTC().Format(time.RFC3339), "records": prepared, "mode": mode,
	})
	fmt.Fprintf(os.Stderr, "prepared %d records, %d collection pages in %.1fs\n", prepared, len(coll), time.Since(t0).Seconds())
	return nil
}

func round3(f float64) float64 { return float64(int(f*1000+0.5)) / 1000 }

// ---------- incremental update ----------

type changeEvent struct {
	Op      string         `json:"op"`
	ID      string         `json:"id"`
	Unit    string         `json:"unit"`
	OldUnit string         `json:"old_unit,omitempty"`
	Type    string         `json:"type"`
	Record  map[string]any `json:"record"`
}

type changeLine struct {
	Op   string         `json:"op"`
	ID   string         `json:"id,omitempty"`
	Unit string         `json:"unit,omitempty"`
	Old  map[string]any `json:"old,omitempty"`
	New  map[string]any `json:"new,omitempty"`
}

func loadEvents(paths []string) ([]changeEvent, error) {
	events := []changeEvent{}
	for _, p := range paths {
		b, err := os.ReadFile(p)
		if err != nil {
			return nil, err
		}
		var one changeEvent
		if err := json.Unmarshal(b, &one); err == nil && one.Op != "" {
			events = append(events, one)
			continue
		}
		var arr []changeEvent
		if err := json.Unmarshal(b, &arr); err != nil {
			return nil, fmt.Errorf("parse change events %s: %w", p, err)
		}
		events = append(events, arr...)
	}
	return events, nil
}

func readContext(root, name string) map[string]any {
	b, err := os.ReadFile(contextPath(root, name))
	if err != nil {
		return nil
	}
	var m map[string]any
	if json.Unmarshal(b, &m) != nil {
		return nil
	}
	return m
}

func searchFromContext(ctx map[string]any, mode string) map[string]any {
	if ctx == nil {
		return nil
	}
	get := func(k string) string {
		if v, ok := ctx[k].(string); ok {
			return v
		}
		return ""
	}
	arr := func(k string) []string {
		res := []string{}
		if v, ok := ctx[k].([]any); ok {
			for _, it := range v {
				if s, ok := it.(string); ok {
					res = append(res, s)
				}
			}
		}
		return res
	}
	joinCap := func(v []string, n int) string {
		if len(v) > n {
			v = v[:n]
		}
		return strings.Join(v, "; ")
	}
	rid := get("rid")
	unit := get("u")
	name := get("id")
	url := get("url")
	title := get("t")
	text := get("t")
	if x := get("x"); x != "" {
		text = x
	} else if secs, ok := ctx["sections"].([]any); ok {
		parts := []string{title}
		for _, s := range secs {
			if pair, ok := s.([]any); ok && len(pair) == 2 {
				if label, _ := pair[0].(string); label == "Source provenance" {
					continue
				}
				if body, _ := pair[1].(string); body != "" {
					parts = append(parts, body)
				}
			}
		}
		text = strings.Join(parts, "\n")
	}
	ot := arr("ot")
	sets := arr("sets")
	places := arr("places")
	topics := arr("topics")
	dates := arr("dates")
	names := arr("names")
	sci := get("sci")
	ds := get("ds")
	_ = rid
	if mode == "agent" {
		subParts := []string{}
		if len(names) > 0 {
			subParts = append(subParts, joinCap(names, 20))
		}
		if len(dates) > 0 {
			subParts = append(subParts, joinCap(dates, 20))
		}
		if len(places) > 0 {
			subParts = append(subParts, joinCap(places, 20))
		}
		if len(sets) > 0 {
			subParts = append(subParts, joinCap(sets, 20))
		}
		sub := strings.Join(subParts, " · ")
		if len(sub) > 500 {
			sub = sub[:500]
		}
		if len(text) > 12000 {
			text = text[:12000]
		}
		return map[string]any{"id": name, "url": url, "u": unit, "ty": get("ty"), "t": title, "sub": sub, "text": text,
			"ot": ot, "sets": sets, "places": places, "topics": topics, "dates": dates, "names": names, "pu": unit}
	}
	if len(text) > 12000 {
		text = text[:12000]
	}
	return map[string]any{"id": name, "url": url, "u": unit, "ty": get("ty"), "t": title, "ds": ds,
		"ot": joinCap(ot, 8), "sets": joinCap(sets, 8), "places": joinCap(places, 6), "dates": joinCap(dates, 6),
		"names": joinCap(names, 8), "sci": sci, "topics": joinCap(topics, 8), "text": text,
		"otu": ot, "setu": sets, "placeu": places, "topicu": topics}
}

func rewriteTracked(path string, addLine []byte, deleteName string) error {
	in, err := os.Open(path)
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	out, err := os.Create(tmp)
	if err != nil {
		in.Close()
		return err
	}
	w := bufio.NewWriterSize(out, 1<<20)
	w.WriteString("{\"tracked\":[\n")
	first := true
	sc := bufio.NewScanner(in)
	sc.Buffer(make([]byte, 128*1024), 8*1024*1024)
	prefix := []byte("{\"name\":\"" + deleteName + "\"")
	for sc.Scan() {
		line := bytes.TrimSpace(sc.Bytes())
		if len(line) < 10 || !bytes.HasPrefix(line, []byte("{\"name\":\"")) {
			continue
		}
		if deleteName != "" && bytes.HasPrefix(line, prefix) {
			continue
		}
		line = bytes.TrimSuffix(line, []byte(","))
		if !first {
			w.WriteString(",\n")
		}
		first = false
		w.Write(line)
	}
	if err := sc.Err(); err != nil {
		in.Close()
		out.Close()
		os.Remove(tmp)
		return err
	}
	in.Close()
	if len(addLine) > 0 {
		if !first {
			w.WriteString(",\n")
		}
		w.Write(addLine)
	}
	w.WriteString("\n]}\n")
	if err := w.Flush(); err != nil {
		out.Close()
		os.Remove(tmp)
		return err
	}
	if err := out.Close(); err != nil {
		os.Remove(tmp)
		return err
	}
	return os.Rename(tmp, path)
}

func appendTrackedLine(path string, line []byte) error {
	f, err := os.OpenFile(path, os.O_RDWR, 0644)
	if err != nil {
		return err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return err
	}
	size := st.Size()
	// compute suffix (trim trailing whitespace) to remove existing closing
	tail := make([]byte, 256)
	n := int64(len(tail))
	if n > size {
		n = size
	}
	if _, err := f.ReadAt(tail[:n], size-n); err != nil {
		return err
	}
	t := bytes.TrimRight(tail[:n], " \n\r\t")
	cut := size - n + int64(len(t))
	if bytes.HasSuffix(t, []byte("]}")) {
		cut -= 2
	} else {
		return fmt.Errorf("unexpected tracked registry suffix")
	}
	t2 := bytes.TrimRight(t[:len(t)-2], " \n\r\t")
	sep := []byte(",\n")
	if bytes.HasSuffix(t2, []byte("[")) {
		sep = []byte("\n")
	}
	if err := f.Truncate(cut); err != nil {
		return err
	}
	if _, err := f.Seek(cut, io.SeekStart); err != nil {
		return err
	}
	if _, err := f.Write(sep); err != nil {
		return err
	}
	if _, err := f.Write(line); err != nil {
		return err
	}
	_, err = f.Write([]byte("\n]}\n"))
	return err
}

func routeLineID(line []byte) string {
	i := bytes.Index(line, []byte("\"id\":"))
	if i < 0 {
		return ""
	}
	j := i + 5
	for j < len(line) && (line[j] == ' ' || line[j] == '\t') {
		j++
	}
	if j >= len(line) || line[j] != '"' {
		return ""
	}
	start := j + 1
	j++
	for j < len(line) {
		if line[j] == '\\' {
			j += 2
			continue
		}
		if line[j] == '"' {
			if bytes.IndexByte(line[start:j], '\\') >= 0 {
				if uq, err := strconv.Unquote(string(line[start-1 : j+1])); err == nil {
					return uq
				}
			}
			return string(line[start:j])
		}
		j++
	}
	return ""
}

func readRouteIDs(path string) map[string]bool {
	out := map[string]bool{}
	f, err := os.Open(path)
	if err != nil {
		return out
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 64*1024), 4*1024*1024)
	for sc.Scan() {
		if id := routeLineID(sc.Bytes()); id != "" {
			out[id] = true
		}
	}
	return out
}

func rewriteUnitRoutes(path string, deleteIDs map[string]bool) error {
	if len(deleteIDs) == 0 {
		return nil
	}
	in, err := os.Open(path)
	if err != nil {
		if os.IsNotExist(err) {
			return nil
		}
		return err
	}
	tmp := path + ".tmp"
	out, err := os.Create(tmp)
	if err != nil {
		in.Close()
		return err
	}
	w := bufio.NewWriterSize(out, 1<<20)
	sc := bufio.NewScanner(in)
	sc.Buffer(make([]byte, 64*1024), 4*1024*1024)
	for sc.Scan() {
		line := sc.Bytes()
		if len(line) == 0 {
			continue
		}
		if id := routeLineID(line); id != "" && deleteIDs[id] {
			continue
		}
		w.Write(line)
		w.WriteByte('\n')
	}
	if err := sc.Err(); err != nil {
		in.Close()
		out.Close()
		os.Remove(tmp)
		return err
	}
	in.Close()
	if err := w.Flush(); err != nil {
		out.Close()
		os.Remove(tmp)
		return err
	}
	if err := out.Close(); err != nil {
		os.Remove(tmp)
		return err
	}
	return os.Rename(tmp, path)
}

func appendRouteLines(path string, lines []byte) error {
	if len(lines) == 0 {
		return nil
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil {
		return err
	}
	defer f.Close()
	if _, err := f.Write(lines); err != nil {
		return err
	}
	return nil
}

func appendUnitRoute(root, unit string, line []byte) error {
	p := filepath.Join(root, routesDir, slugify(unit)+".jsonl")
	_ = os.MkdirAll(filepath.Dir(p), 0755)
	f, err := os.OpenFile(p, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil {
		return err
	}
	defer f.Close()
	if _, err := f.Write(line); err != nil {
		return err
	}
	_, err = f.Write([]byte("\n"))
	return err
}

func appendPagesRoute(root string, line []byte) error {
	p := filepath.Join(root, routesDir, "pages.jsonl")
	f, err := os.OpenFile(p, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil {
		return err
	}
	defer f.Close()
	f.Write(line)
	f.Write([]byte("\n"))
	return nil
}

func trackedContains(path, name string) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	prefix := []byte("{\"name\":\"" + name + "\"")
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 128*1024), 8*1024*1024)
	for sc.Scan() {
		if bytes.HasPrefix(bytes.TrimSpace(sc.Bytes()), prefix) {
			return true
		}
	}
	return false
}

func sliceSetEqual(a, b []string) bool {
	if len(a) != len(b) {
		return false
	}
	seen := make(map[string]int, len(a))
	for _, x := range a {
		seen[x]++
	}
	for _, x := range b {
		if seen[x] == 0 {
			return false
		}
		seen[x]--
	}
	return true
}

func statsRelevantChange(oldRec, rec *Rec) (bool, bool, bool, bool) {
	// returns changed, unitOrTypeChanged, collectionsChanged, objectTypesOrSourceChanged
	if oldRec == nil {
		return true, true, true, true
	}
	unitChanged := oldRec.Unit != rec.Unit
	typeChanged := oldRec.Type != rec.Type
	setsChanged := !sliceSetEqual(oldRec.Sets, rec.Sets)
	objChanged := !sliceSetEqual(oldRec.ObjectTypes, rec.ObjectTypes)
	sourceChanged := oldRec.DataSource != rec.DataSource
	changed := unitChanged || typeChanged || setsChanged || objChanged || sourceChanged
	return changed, unitChanged || typeChanged, setsChanged, objChanged || sourceChanged
}

func runIncremental(root, mode string, changed []string) error {
	t0 := time.Now()
	events, err := loadEvents(changed)
	if err != nil {
		return err
	}
	unitNames := unitNameMap(root)
	dupCanon := map[string]string{}
	if b, err := os.ReadFile(filepath.Join(root, "generated", "duplicate-canonical.json")); err == nil {
		_ = json.Unmarshal(b, &dupCanon)
	}
	ignoredDuplicates := 0
	batchPath := filepath.Join(root, "generated", "tracked-batch.jsonl")
	type batchSpec struct{ op, name, title, tpl string }
	batchOrder := []string{}
	batchByName := map[string]batchSpec{}
	batchAdded := map[string]bool{}
	_ = os.Remove(batchPath)
	appendBatch := func(op, name, title, tpl string) {
		if _, ok := batchByName[name]; !ok {
			batchOrder = append(batchOrder, name)
		}
		batchByName[name] = batchSpec{op: op, name: name, title: title, tpl: tpl}
		if op != "remove" {
			batchAdded[name] = true
		} else {
			delete(batchAdded, name)
		}
	}
	deletedRouteIDs := map[string]map[string]bool{}
	routeMovedUnits := map[string]bool{}
	routeMoves := []map[string]any{}
	deletedPageRoutes := map[string]bool{}
	addedRouteLines := map[string][]byte{}
	addedPageLines := map[string][]byte{}
	changesFile := filepath.Join(root, changesPath)
	cf, err := os.Create(changesFile + ".tmp")
	if err != nil {
		return err
	}
	cw := bufio.NewWriterSize(cf, 1<<20)
	affected := []string{}
	deleted := []string{}
	changedBase := map[string]bool{}
	type collKey struct{ unit, name string }
	changedColl := map[collKey]bool{}
	type statOp struct {
		add     bool
		missing bool
		rec     *Rec
	}
	statOps := []statOp{}
	ip := instPrefix(mode)

	for _, ev := range events {
		op := ev.Op
		if op == "" {
			return fmt.Errorf("event missing op")
		}
		unit := strings.ToUpper(ev.Unit)
		if unit == "" && ev.Record != nil {
			unit = strings.ToUpper(firstNonEmpty(valString(ev.Record["unitCode"]), valString(mget(mapAt(ev.Record, "content"), "unit_code"))))
		}
		rid := ev.ID
		if rid == "" && ev.Record != nil {
			rid = canonicalRID(ev.Record)
		}
		if rid == "" {
			return fmt.Errorf("event missing id")
		}
		if strings.ContainsAny(rid, "/\\") {
			return fmt.Errorf("unsafe id %q", rid)
		}
		if canon, ok := dupCanon[rid]; ok && strings.TrimSpace(canon) != "" {
			cu := strings.ToUpper(canon)
			if unit != "" && unit != cu {
				ignoredDuplicates++
				continue
			}
		}
		var rec *Rec
		if op == "update" || op == "add" {
			if ev.Record == nil {
				return fmt.Errorf("event missing record")
			}
			r, err := buildRec(ev.Record, unit, mode, unitNames)
			if err != nil {
				return err
			}
			rec = r
			if unit == "" {
				unit = rec.Unit
			}
		}
		oldUnit := strings.ToUpper(ev.OldUnit)
		if oldUnit == "" {
			oldUnit = unit
		}
		oldName := "object/" + slugify(oldUnit) + "/" + rid
		if mode == "agent" {
			oldName = "r/" + shortShard(rid) + "/" + rid
		}
		name := oldName
		if rec != nil && rec.Name != "" {
			name = rec.Name
		}
		cp := contextPath(root, name)
		oldCp := contextPath(root, oldName)
		oldCtx := readContext(root, oldName)
		if oldCtx == nil && oldName != name {
			oldCtx = readContext(root, name)
			if oldCtx != nil {
				oldName = name
				oldCp = cp
			}
		}
		oldSearch := searchFromContext(oldCtx, mode)
		if oldCtx != nil && unit == "" {
			if u, ok := oldCtx["u"].(string); ok {
				unit = u
			}
		}
		var oldRec *Rec
		if oldCtx != nil {
			oldRec = recFromContext(oldCtx, mode)
		}
		switch op {
		case "delete":
			deleted = append(deleted, name)
			if oldRec != nil {
				statOps = append(statOps, statOp{add: false, rec: oldRec})
			} else {
				statOps = append(statOps, statOp{add: false, missing: true, rec: &Rec{Unit: unit}})
			}
			if oldRec != nil {
				for _, s := range oldRec.Sets {
					changedColl[collKey{oldRec.Unit, s}] = true
				}
			}
			_ = os.Remove(cp)
			_ = os.Remove(filepath.Join(root, "public", name+".html"))
			appendBatch("remove", name, "", "")
			if unit != "" {
				slug := slugify(unit)
				if deletedRouteIDs[slug] == nil {
					deletedRouteIDs[slug] = map[string]bool{}
				}
				deletedRouteIDs[slug][name] = true
			}
			line, _ := json.Marshal(changeLine{Op: "delete", ID: rid, Unit: unit, Old: oldSearch})
			cw.Write(line)
			cw.WriteByte('\n')
			changedBase["index"] = true
			changedBase[ip] = true
			if unit != "" {
				changedBase[ip+"/"+slugify(unit)] = true
			}
		case "update", "add":
			if rec == nil {
				return fmt.Errorf("event missing record")
			}
			if err := writeJSON(cp, rec.Ctx); err != nil {
				return err
			}
			if op == "add" {
				if oldName != rec.Name {
					_ = os.Remove(oldCp)
					_ = os.Remove(filepath.Join(root, "public", oldName+".html"))
					appendBatch("remove", oldName, "", "")
				}
				appendBatch("ensure", rec.Name, "", rec.Template)
				if !deletedRouteIDs[slugify(rec.Unit)][rec.Name] {
					rline, _ := json.Marshal(map[string]any{"id": rec.Name, "url": rec.URL, "unit": rec.Unit, "family": "record", "title": rec.Title})
					addedRouteLines[slugify(rec.Unit)] = append(addedRouteLines[slugify(rec.Unit)], append(rline, '\n')...)
				}
			} else if oldRec != nil && (oldName != rec.Name || strings.ToUpper(oldRec.Unit) != strings.ToUpper(rec.Unit)) {
				if oldName != rec.Name {
					_ = os.Remove(oldCp)
					_ = os.Remove(filepath.Join(root, "public", oldName+".html"))
					appendBatch("remove", oldName, "", "")
					appendBatch("ensure", rec.Name, "", rec.Template)
				}
				if oldRec.Unit != "" {
					oldSlug := slugify(oldRec.Unit)
					if deletedRouteIDs[oldSlug] == nil {
						deletedRouteIDs[oldSlug] = map[string]bool{}
					}
					deletedRouteIDs[oldSlug][oldName] = true
					routeMovedUnits[oldSlug] = true
				}
				rline, _ := json.Marshal(map[string]any{"id": rec.Name, "url": rec.URL, "unit": rec.Unit, "family": "record", "title": rec.Title})
				addedRouteLines[slugify(rec.Unit)] = append(addedRouteLines[slugify(rec.Unit)], append(rline, '\n')...)
				routeMovedUnits[slugify(rec.Unit)] = true
				routeMoves = append(routeMoves, map[string]any{"old_name": oldName, "new_name": rec.Name, "old_url": oldRec.URL, "new_url": rec.URL, "old_unit": oldRec.Unit, "new_unit": rec.Unit})
				if oldRec != nil && oldRec.Unit != rec.Unit {
					changedBase[ip+"/"+slugify(oldRec.Unit)] = true
				}
			}
			affected = append(affected, rec.Name)
			line, _ := json.Marshal(changeLine{Op: op, ID: rec.Name, Unit: rec.Unit, Old: oldSearch, New: rec.Search})
			cw.Write(line)
			cw.WriteByte('\n')
			relevant, unitOrType, setsChanged, objOrSource := statsRelevantChange(oldRec, rec)
			if op == "add" || oldRec == nil {
				statOps = append(statOps, statOp{add: true, rec: rec})
				changedBase["index"] = true
				changedBase[ip] = true
				if rec.Unit != "" {
					changedBase[ip+"/"+slugify(rec.Unit)] = true
				}
				for _, s := range rec.Sets {
					changedColl[collKey{rec.Unit, s}] = true
				}
			} else if relevant {
				statOps = append(statOps, statOp{add: false, rec: oldRec}, statOp{add: true, rec: rec})
				if setsChanged {
					for _, s := range rec.Sets {
						changedColl[collKey{rec.Unit, s}] = true
					}
					for _, s := range oldRec.Sets {
						changedColl[collKey{oldRec.Unit, s}] = true
					}
				}
				if unitOrType || objOrSource {
					changedBase["index"] = true
					changedBase[ip] = true
				}
				if rec.Unit != "" {
					changedBase[ip+"/"+slugify(rec.Unit)] = true
				}
				if unitOrType && oldRec.Unit != "" && oldRec.Unit != rec.Unit {
					changedBase[ip+"/"+slugify(oldRec.Unit)] = true
				}
			}
		default:
			return fmt.Errorf("unknown op %q", op)
		}
	}
	if err := cw.Flush(); err != nil {
		return err
	}
	if err := cf.Close(); err != nil {
		return err
	}
	if err := os.Rename(changesFile+".tmp", changesFile); err != nil {
		return err
	}
	if len(batchOrder) > 0 {
		lines := make([]string, 0, len(batchOrder))
		for _, name := range batchOrder {
			sp := batchByName[name]
			m := map[string]any{"op": sp.op, "name": sp.name}
			if sp.op != "remove" {
				m["title"] = sp.title
				m["template"] = sp.tpl
			}
			b, _ := json.Marshal(m)
			lines = append(lines, string(b))
		}
		if err := os.WriteFile(batchPath+".tmp", []byte(strings.Join(lines, "\n")+"\n"), 0644); err != nil {
			return err
		}
		if err := os.Rename(batchPath+".tmp", batchPath); err != nil {
			return err
		}
	}
	for slug, set := range deletedRouteIDs {
		if err := rewriteUnitRoutes(filepath.Join(root, routesDir, slug+".jsonl"), set); err != nil {
			return err
		}
	}
	for slug, lines := range addedRouteLines {
		if err := appendRouteLines(filepath.Join(root, routesDir, slug+".jsonl"), lines); err != nil {
			return err
		}
	}
	if len(statOps) > 0 {
		for _, n := range []string{"index", "about", "rights", "licences", "developers", "search"} {
			changedBase[n] = true
		}
		changedBase[ip] = true
	}
	if len(statOps) > 0 || len(changedBase) > 0 || len(changedColl) > 0 {
		st := newStats()
		if b, err := os.ReadFile(filepath.Join(root, statsPath)); err == nil {
			_ = json.Unmarshal(b, st)
		}
		if st.Units == nil {
			st.Units = map[string]*UnitStats{}
		}
		if st.Types == nil {
			st.Types = map[string]int{}
		}
		if st.ObjTypes == nil {
			st.ObjTypes = map[string]int{}
		}
		if st.Collections == nil {
			st.Collections = map[string]int{}
		}
		for _, op := range statOps {
			if op.add {
				st.add(op.rec)
			} else if op.missing {
				st.removeUnit(op.rec.Unit)
			} else {
				st.remove(op.rec)
			}
		}
		if err := writeJSON(filepath.Join(root, statsPath), st); err != nil {
			return err
		}
		namesOut := map[string]string{}
		for code, us := range st.Units {
			namesOut[code] = unitNameFor(code, unitNames, us)
		}
		_ = writeJSON(filepath.Join(root, "generated", "unit-names.json"), namesOut)
		base := basePageContexts(mode, st, namesOut)
		pagesRoutePath := filepath.Join(root, routesDir, "pages.jsonl")
		routedPages := readRouteIDs(pagesRoutePath)
		cbNames := make([]string, 0, len(changedBase))
		for name := range changedBase {
			cbNames = append(cbNames, name)
		}
		sort.Strings(cbNames)
		for _, name := range cbNames {
			ctx, ok := base[name]
			if !ok {
				continue
			}
			if name == "index" {
				ctx["heading"] = "Smithsonian Open Access collections"
				ctx["url"] = "/"
			} else if name == ip {
				ctx["heading"] = "Institutions and units"
				ctx["url"] = "/" + ip
			} else if strings.HasPrefix(name, ip+"/") {
				ctx["heading"] = ctx["name"]
				ctx["url"] = "/" + name
			} else if h, ok := map[string]string{"search": "Search the collections", "about": "About this experiment", "rights": "Data, rights and attribution", "licences": "Data, rights and attribution", "developers": "Developers and data"}[name]; ok {
				ctx["heading"] = h
				ctx["url"] = "/" + name
			}
			normalizePageCtx(ctx)
			ctxPath := contextPath(root, name)
			if err := writeJSON(ctxPath, ctx); err != nil {
				return err
			}
			tname := name
			routeID := name
			if name == "index" {
				tname = "/"
				routeID = "/"
			}
			if !batchAdded[tname] && !routedPages[tname] {
				tpl, url := "templates/home.html", "/"
				switch {
				case name == ip:
					tpl, url = "templates/institutions.html", "/"+ip
				case strings.HasPrefix(name, ip+"/"):
					tpl, url = "templates/institution.html", "/"+name
				}
				appendBatch("ensure", tname, "", tpl)
				routedPages[tname] = true
				rline, _ := json.Marshal(map[string]any{"id": routeID, "url": url, "unit": "PAGES", "family": "page", "title": ""})
				addedPageLines[routeID] = append(addedPageLines[routeID], append(rline, '\n')...)
			}
			affected = append(affected, tname)
		}
		if mode == "faithful" {
			ckList := make([]collKey, 0, len(changedColl))
			for k := range changedColl {
				ckList = append(ckList, k)
			}
			sort.Slice(ckList, func(i, j int) bool {
				if ckList[i].unit != ckList[j].unit {
					return ckList[i].unit < ckList[j].unit
				}
				return ckList[i].name < ckList[j].name
			})
			for _, k := range ckList {
				us := st.Units[k.unit]
				count := 0
				if us != nil {
					count = us.Collections[k.name]
				}
				slug := slugify(k.name)
				if len(slug) > 70 {
					slug = slug[:70]
				}
				page := "collections/" + slugify(k.unit) + "/" + slug + "-" + hashHex(k.unit+"\x00"+k.name, 10)
				if count > 0 {
					usName := unitNameFor(k.unit, namesOut, us)
					ctx := map[string]any{"mode": mode, "unit": k.unit, "unit_name": usName, "unit_slug": slugify(k.unit), "name": k.name, "count": count, "slug": slug, "search": "/search?coll=" + k.name, "heading": k.name, "url": "/" + page}
					normalizePageCtx(ctx)
					ctxPath := contextPath(root, page)
					if err := writeJSON(ctxPath, ctx); err != nil {
						return err
					}
					if !batchAdded[page] && !routedPages[page] {
						appendBatch("ensure", page, "", "templates/collection.html")
						routedPages[page] = true
						rline, _ := json.Marshal(map[string]any{"id": page, "url": "/" + page, "unit": "PAGES", "family": "page", "title": ""})
						addedPageLines[page] = append(addedPageLines[page], append(rline, '\n')...)
					}
					affected = append(affected, page)
				} else {
					ctxPath := contextPath(root, page)
					_ = os.Remove(ctxPath)
					_ = os.Remove(filepath.Join(root, "public", page+".html"))
					if routedPages[page] || batchAdded[page] {
						appendBatch("remove", page, "", "")
						routedPages[page] = false
						deletedPageRoutes[page] = true
					}
				}
			}
		}
	}
	if len(deletedPageRoutes) > 0 {
		if err := rewriteUnitRoutes(filepath.Join(root, routesDir, "pages.jsonl"), deletedPageRoutes); err != nil {
			return err
		}
	}
	if len(addedPageLines) > 0 {
		buf := []byte{}
		keys := make([]string, 0, len(addedPageLines))
		for k := range addedPageLines {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			buf = append(buf, addedPageLines[k]...)
		}
		if err := appendRouteLines(filepath.Join(root, routesDir, "pages.jsonl"), buf); err != nil {
			return err
		}
	}
	movedUnits := make([]string, 0, len(routeMovedUnits))
	for u := range routeMovedUnits {
		movedUnits = append(movedUnits, u)
	}
	sort.Strings(movedUnits)
	rep := map[string]any{
		"events": len(events), "ignored_duplicates": ignoredDuplicates, "seconds": round3(time.Since(t0).Seconds()), "mode": mode,
		"affected_names": affected, "deleted_names": deleted, "needs_full_fallback": false,
		"route_move_units": movedUnits, "route_moves": routeMoves,
		"stats_updated": len(statOps) > 0 || len(changedBase) > 0 || len(changedColl) > 0,
	}
	_ = writeJSON(filepath.Join(root, prepReportPath), rep)
	return nil
}

func recFromContext(ctx map[string]any, mode string) *Rec {
	get := func(k string) string {
		if v, ok := ctx[k].(string); ok {
			return v
		}
		return ""
	}
	arr := func(k string) []string {
		res := []string{}
		if v, ok := ctx[k].([]any); ok {
			for _, it := range v {
				if s, ok := it.(string); ok {
					res = append(res, s)
				}
			}
		}
		return res
	}
	r := &Rec{
		RID: get("rid"), Unit: get("u"), Type: get("ty"), Title: get("t"), DataSource: get("ds"),
		ObjectTypes: arr("ot"), Sets: arr("sets"), Places: arr("places"), Topics: arr("topics"),
		Dates: arr("dates"), Names: arr("names"), Sci: get("sci"),
	}
	// fallback: pull from sections for faithful contexts lacking arrays
	if len(r.Sets) == 0 && len(r.ObjectTypes) == 0 {
		// no structured arrays stored previously; approximate by none (stats drift limited to legacy data)
	}
	return r
}

// ---------- analysis ----------

func runAnalyze(root, raw string, outPath string, workers int) error {
	t0 := time.Now()
	files, err := listRawFiles(raw)
	if err != nil {
		return err
	}
	type unitAgg struct {
		Files       int              `json:"files"`
		Bytes       int64            `json:"bytes"`
		Lines       int              `json:"lines"`
		BytesByUnit map[string]int64 `json:"-"`
	}
	_ = unitAgg{}
	type result struct {
		recs        int
		bytes       int64
		lines       int
		units       map[string]int
		types       map[string]int
		access      map[string]int
		mediaRecs   int
		mediaItems  int
		mediaAccess map[string]int
		keys        map[string]int
		ftkeys      map[string]int
		iskeys      map[string]int
		sets        map[string]int
		rids        map[string]dupInfo
		err         error
	}
	workersN := workers
	if workersN <= 0 {
		workersN = runtime.NumCPU()
	}
	fileCh := make(chan rawFile)
	resCh := make(chan result, workersN)
	var wg sync.WaitGroup
	for w := 0; w < workersN; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			r := result{units: map[string]int{}, types: map[string]int{}, access: map[string]int{}, mediaAccess: map[string]int{}, keys: map[string]int{}, ftkeys: map[string]int{}, iskeys: map[string]int{}, sets: map[string]int{}, rids: map[string]dupInfo{}}
			for f := range fileCh {
				st, _ := os.Stat(f.path)
				if st != nil {
					r.bytes += st.Size()
				}
				err := iterFile(f.path, func(rec map[string]any) error {
					r.lines++
					r.recs++
					unit := strings.ToUpper(firstNonEmpty(valString(rec["unitCode"]), f.unit))
					r.units[unit]++
					typ := valString(rec["type"])
					r.types[typ]++
					c := mapAt(rec, "content")
					dnr := mapAt(c, "descriptiveNonRepeating")
					rid := canonicalRID(rec)
					if rid != "" {
						di := r.rids[rid]
						di.Unit = firstNonEmpty(di.Unit, unit)
						di.Count++
						r.rids[rid] = di
					}
					acc := firstNonEmpty(accessString(mget(dnr, "metadata_usage")), accessString(mget(c, "metadata_usage")), accessString(rec["metadata_usage"]))
					if acc == "" {
						acc = "(none)"
					}
					r.access[acc]++
					if c != nil {
						for k := range c {
							r.keys[k]++
						}
						if ft := mapAt(c, "freetext"); ft != nil {
							for k := range ft {
								r.ftkeys[k]++
							}
							if sn, ok := ft["setName"]; ok {
								for _, s := range toStrings(sn) {
									if s != "" {
										r.sets[s]++
									}
								}
							}
						}
						if is := mapAt(c, "indexedStructured"); is != nil {
							for k := range is {
								r.iskeys[k]++
							}
						}
					}
					media, mc := mediaRows(dnr, c)
					if mc > 0 || len(media) > 0 {
						r.mediaRecs++
						r.mediaItems += mc
						for _, m := range media {
							r.mediaAccess[accessString(m["a"])]++
						}
					}
					return nil
				})
				if err != nil {
					r.err = err
					break
				}
			}
			resCh <- r
		}()
	}
	go func() {
		for _, f := range files {
			fileCh <- f
		}
		close(fileCh)
		wg.Wait()
		close(resCh)
	}()
	ag := result{units: map[string]int{}, types: map[string]int{}, access: map[string]int{}, mediaAccess: map[string]int{}, keys: map[string]int{}, ftkeys: map[string]int{}, iskeys: map[string]int{}, sets: map[string]int{}, rids: map[string]dupInfo{}}
	for r := range resCh {
		if r.err != nil {
			return r.err
		}
		ag.recs += r.recs
		ag.bytes += r.bytes
		ag.lines += r.lines
		ag.mediaRecs += r.mediaRecs
		ag.mediaItems += r.mediaItems
		for k, v := range r.units {
			ag.units[k] += v
		}
		for k, v := range r.types {
			ag.types[k] += v
		}
		for k, v := range r.access {
			ag.access[k] += v
		}
		for k, v := range r.mediaAccess {
			ag.mediaAccess[k] += v
		}
		for k, v := range r.keys {
			ag.keys[k] += v
		}
		for k, v := range r.ftkeys {
			ag.ftkeys[k] += v
		}
		for k, v := range r.iskeys {
			ag.iskeys[k] += v
		}
		for k, v := range r.sets {
			ag.sets[k] += v
		}
		for k, v := range r.rids {
			di := ag.rids[k]
			di.Count += v.Count
			if di.Unit == "" {
				di.Unit = v.Unit
			}
			ag.rids[k] = di
		}
	}
	dupCount := 0
	dupExtra := 0
	dupUnits := map[string]int{}
	dups := map[string]any{}
	for k, v := range ag.rids {
		if v.Count > 1 {
			dupCount++
			dupExtra += v.Count - 1
			dupUnits[v.Unit] += v.Count - 1
			dups[k] = map[string]any{"count": v.Count, "first_unit": v.Unit}
		}
	}
	out := map[string]any{
		"generated": time.Now().UTC().Format(time.RFC3339), "seconds": round3(time.Since(t0).Seconds()),
		"files": len(files), "bytes": ag.bytes, "lines": ag.lines, "records": ag.recs,
		"unique_record_ids": len(ag.rids), "duplicate_ids": dupCount, "duplicate_extra_occurrences": dupExtra,
		"units": ag.units, "types": ag.types, "access": ag.access,
		"media_records": ag.mediaRecs, "media_items": ag.mediaItems, "media_access": ag.mediaAccess,
		"unique_setnames": len(ag.sets), "content_keys": ag.keys, "freetext_keys": ag.ftkeys, "indexed_keys": ag.iskeys,
	}
	if outPath != "" {
		_ = writeJSON(outPath, out)
		_ = writeJSON(filepath.Join(filepath.Dir(outPath), "duplicates.json"), dups)
	}
	b, _ := json.MarshalIndent(out, "", " ")
	fmt.Println(string(b))
	return nil
}

// ---------- main ----------

func main() {
	var opt Options
	flag.StringVar(&opt.root, "root", ".", "project root")
	flag.StringVar(&opt.raw, "raw", "", "raw data root (directory containing unit directories)")
	flag.StringVar(&opt.mode, "mode", "faithful", "faithful or agent")
	flag.IntVar(&opt.workers, "workers", 0, "worker count")
	flag.IntVar(&opt.limit, "limit", 0, "record limit (0 = all)")
	flag.Var(&opt.changed, "changed", "change event JSON file (repeatable)")
	flag.BoolVar(&opt.analyze, "analyze", false, "analyze raw corpus and write counts")
	flag.StringVar(&opt.analyzeOut, "analyze-out", "", "analysis JSON output path")
	flag.Parse()
	modeFlag = opt.mode
	if opt.raw == "" {
		opt.raw = filepath.Join(opt.root, "..", "data", "smithsonian", "raw")
	}
	var err error
	if opt.analyze {
		err = runAnalyze(opt.root, opt.raw, opt.analyzeOut, opt.workers)
	} else if len(opt.changed) > 0 {
		err = runIncremental(opt.root, opt.mode, []string(opt.changed))
	} else {
		err = prepareFull(opt.root, opt.raw, opt.mode, opt.workers, opt.limit)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
}
