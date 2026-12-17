// Load generator: N concurrent token streams over SSE, WebSocket, or straight
// to the fake LLM. Closed loop: each client asks again as soon as its answer
// ends. Only answers that start after the ramp and before the hold ends are
// measured.
package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/gorilla/websocket"
)

// Histogram with 0.1 ms buckets up to 60 s; exact enough for p99 of ms values.
const bucket = 100 * time.Microsecond
const nb = 600_000

type hist struct{ b [nb]atomic.Int64 }

func (h *hist) add(d time.Duration) {
	i := int(d / bucket)
	if i >= nb {
		i = nb - 1
	}
	if i < 0 {
		i = 0
	}
	h.b[i].Add(1)
}

func (h *hist) pct(ps ...float64) []float64 {
	var total int64
	for i := range h.b {
		total += h.b[i].Load()
	}
	out := make([]float64, len(ps))
	if total == 0 {
		return out
	}
	for k, p := range ps {
		want := int64(float64(total)*p + 0.5)
		if want < 1 {
			want = 1
		}
		var c int64
		for i := range h.b {
			c += h.b[i].Load()
			if c >= want {
				out[k] = float64(i) * float64(bucket) / 1e6 // ms, lower bucket edge
				break
			}
		}
	}
	return out
}

type row struct {
	Rid     string  `json:"rid"`
	Start   int64   `json:"start_ns"`
	TTFTms  float64 `json:"ttft_ms"`
	Tokens  int     `json:"tokens"`
	Done    bool    `json:"done"`
	Err     string  `json:"err,omitempty"`
	MaxGap  float64 `json:"max_gap_ms"`
	CloseNs int64   `json:"close_ns,omitempty"`
	EndNs   int64   `json:"end_ns"`
}

var (
	mode       = flag.String("mode", "sse", "sse | ws | upstream")
	target     = flag.String("url", "", "endpoint")
	n          = flag.Int("n", 100, "concurrent streams")
	ramp       = flag.Duration("ramp", 5*time.Second, "time to open all streams")
	hold       = flag.Duration("hold", 30*time.Second, "measured window after ramp")
	drain      = flag.Duration("drain", 15*time.Second, "time for in-flight answers to finish after hold")
	abortAfter = flag.Duration("abort-after", 0, "disconnect test: close the connection this long after the first token; one answer per client")
	expect     = flag.Int("tokens", 300, "tokens per full answer")
	out        = flag.String("out", "", "gzip JSONL of per-answer rows")
	label      = flag.String("label", "", "free text echoed in the summary")

	ttft, gap   hist
	rows        []row
	rowsMu      sync.Mutex
	t0          time.Time
	measureFrom time.Time
	measureTo   time.Time
)

const body = `{"model":"fake","stream":true,"messages":[{"role":"user","content":"hi"}]}`

// recorder tracks one answer.
type recorder struct {
	r        row
	measured bool
	start    time.Time
	last     time.Time
}

func newRec(rid string) *recorder {
	now := time.Now()
	return &recorder{r: row{Rid: rid, Start: now.UnixNano()}, start: now,
		measured: *abortAfter > 0 || (!now.Before(measureFrom) && now.Before(measureTo))}
}

func (c *recorder) token() {
	now := time.Now()
	if c.r.Tokens == 0 {
		d := now.Sub(c.start)
		c.r.TTFTms = float64(d) / 1e6
		if c.measured {
			ttft.add(d)
		}
	} else {
		g := now.Sub(c.last)
		if ms := float64(g) / 1e6; ms > c.r.MaxGap {
			c.r.MaxGap = ms
		}
		if c.measured {
			gap.add(g)
		}
	}
	c.last = now
	c.r.Tokens++
}

func (c *recorder) finish(err error) {
	c.r.EndNs = time.Now().UnixNano()
	if err != nil && c.r.Err == "" {
		c.r.Err = err.Error()
	}
	if c.measured {
		rowsMu.Lock()
		rows = append(rows, c.r)
		rowsMu.Unlock()
	}
}

var client = &http.Client{Transport: &http.Transport{
	DialContext:         (&net.Dialer{Timeout: 10 * time.Second}).DialContext,
	MaxIdleConns:        0,
	MaxIdleConnsPerHost: 100_000,
	DisableCompression:  true,
}}

// sseAnswer reads one streamed answer. Tokens are "data:" lines other than [DONE].
func sseAnswer(ctx context.Context, rid string) {
	rc := newRec(rid)
	var req *http.Request
	if *mode == "upstream" {
		req, _ = http.NewRequestWithContext(ctx, "POST", *target, strings.NewReader(body))
		req.Header.Set("content-type", "application/json")
		req.Header.Set("x-request-id", rid)
	} else {
		req, _ = http.NewRequestWithContext(ctx, "GET", *target+"?rid="+rid, nil)
		req.Header.Set("accept", "text/event-stream") // what a browser EventSource sends
	}
	actx, cancel := context.WithCancel(ctx)
	defer cancel()
	req = req.WithContext(actx)
	resp, err := client.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			rc.finish(nil) // cut at drain end before headers: incomplete, not an error
		} else {
			rc.finish(err)
		}
		return
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		rc.finish(fmt.Errorf("http %d", resp.StatusCode))
		return
	}
	var timer *time.Timer
	br := bufio.NewReaderSize(resp.Body, 4096)
	for {
		line, err := br.ReadSlice('\n')
		if err != nil {
			if rc.r.CloseNs != 0 {
				rc.finish(nil) // our own disconnect
			} else if ctx.Err() != nil {
				rc.finish(nil) // cut at drain end: incomplete, not an error
			} else {
				rc.finish(err)
			}
			return
		}
		if !bytes.HasPrefix(line, []byte("data:")) {
			continue // blank separator, comment/ping, event: lines
		}
		d := bytes.TrimSpace(line[5:])
		if bytes.Equal(d, []byte("[DONE]")) {
			rc.r.Done = true
			rc.finish(nil)
			// read to EOF so the connection can be reused if the server ends it
			io.Copy(io.Discard, io.LimitReader(resp.Body, 1<<16))
			return
		}
		rc.token()
		if *abortAfter > 0 && timer == nil {
			timer = time.AfterFunc(*abortAfter, func() {
				rc.r.CloseNs = time.Now().UnixNano()
				cancel() // closes the TCP connection (HTTP/1.1, body unread)
			})
		}
	}
}

var dialer = &websocket.Dialer{HandshakeTimeout: 10 * time.Second, ReadBufferSize: 4096, WriteBufferSize: 1024}

// wsClient keeps one socket open and asks for answers on it in a loop.
func wsClient(ctx context.Context, id int) {
	conn, _, err := dialer.DialContext(ctx, *target, nil)
	if err != nil {
		rc := newRec(fmt.Sprintf("w%d-dial", id))
		rc.finish(err)
		return
	}
	defer conn.Close()
	go func() { <-ctx.Done(); conn.Close() }()
	for seq := 0; ; seq++ {
		if *abortAfter == 0 && time.Now().After(measureTo) {
			return
		}
		rid := fmt.Sprintf("w%d-%d", id, seq)
		rc := newRec(rid)
		if err := conn.WriteMessage(websocket.TextMessage, []byte(rid)); err != nil {
			if ctx.Err() == nil {
				rc.finish(err)
			}
			return
		}
		var timer *time.Timer
		for {
			_, msg, err := conn.ReadMessage()
			if err != nil {
				if rc.r.CloseNs != 0 || ctx.Err() != nil {
					rc.finish(nil)
				} else {
					rc.finish(err)
				}
				return
			}
			if string(msg) == "[DONE]" {
				rc.r.Done = true
				rc.finish(nil)
				break
			}
			rc.token()
			if *abortAfter > 0 && timer == nil {
				timer = time.AfterFunc(*abortAfter, func() {
					rc.r.CloseNs = time.Now().UnixNano()
					conn.NetConn().Close() // abrupt close, like a killed tab
				})
			}
		}
		if *abortAfter > 0 {
			return
		}
	}
}

// errKind groups error strings: drops request URLs and socket addresses.
func errKind(e string) string {
	if i := strings.LastIndex(e, ": "); i >= 0 && strings.HasPrefix(e, "Get ") {
		e = e[strings.Index(e, "\": ")+3:]
	}
	if strings.HasPrefix(e, "read tcp") || strings.HasPrefix(e, "write tcp") {
		if i := strings.LastIndex(e, ": "); i >= 0 {
			e = e[:strings.Index(e, " ")] + " tcp: " + e[i+2:]
		}
	}
	return e
}

func main() {
	flag.Parse()
	t0 = time.Now()
	measureFrom = t0.Add(*ramp)
	measureTo = measureFrom.Add(*hold)
	if *abortAfter > 0 {
		measureTo = t0.Add(24 * time.Hour)
	}
	end := measureTo.Add(*drain)
	if *abortAfter > 0 {
		end = t0.Add(*ramp + *abortAfter + 15*time.Second)
	}
	ctx, cancel := context.WithDeadline(context.Background(), end)
	defer cancel()

	var wg sync.WaitGroup
	for i := 0; i < *n; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			time.Sleep(time.Duration(i) * *ramp / time.Duration(*n))
			if *mode == "ws" {
				wsClient(ctx, i)
				return
			}
			for seq := 0; ; seq++ {
				if ctx.Err() != nil || (*abortAfter == 0 && time.Now().After(measureTo)) {
					return
				}
				sseAnswer(ctx, fmt.Sprintf("c%d-%d", i, seq))
				if *abortAfter > 0 {
					return
				}
			}
		}(i)
	}
	wg.Wait()

	var answers, done, errs, incomplete, toks int
	errSample := map[string]int{}
	for _, r := range rows {
		answers++
		toks += r.Tokens
		switch {
		case r.Done:
			done++
		case r.Err != "":
			errs++
			k := errKind(r.Err)
			errSample[k]++
		case r.CloseNs == 0:
			incomplete++
		}
	}
	tp := ttft.pct(0.5, 0.9, 0.99, 1)
	gp := gap.pct(0.5, 0.99, 0.999, 1)
	delivered := 0.0
	if answers > 0 {
		delivered = float64(toks) / float64(answers**expect)
	}
	sum := map[string]any{
		"label": *label, "mode": *mode, "url": *target, "n": *n,
		"ramp_s": ramp.Seconds(), "hold_s": hold.Seconds(), "abort_after_s": abortAfter.Seconds(),
		"answers": answers, "done": done, "errors": errs, "incomplete": incomplete,
		"tokens": toks, "delivered": delivered, "error_samples": errSample,
		"ttft_p50_ms": tp[0], "ttft_p90_ms": tp[1], "ttft_p99_ms": tp[2], "ttft_max_ms": tp[3],
		"gap_p50_ms": gp[0], "gap_p99_ms": gp[1], "gap_p999_ms": gp[2], "gap_max_ms": gp[3],
		"wall_s": time.Since(t0).Seconds(),
	}
	if *out != "" {
		f, err := os.Create(*out)
		if err == nil {
			z := gzip.NewWriter(f)
			enc := json.NewEncoder(z)
			for _, r := range rows {
				enc.Encode(r)
			}
			z.Close()
			f.Close()
		}
	}
	json.NewEncoder(os.Stdout).Encode(sum)
}
