package main

import "testing"

func TestErrKind(t *testing.T) {
	cases := map[string]string{
		`Get "http://fastify:8000/sse?rid=c1-1": context deadline exceeded`:                                       "context deadline exceeded",
		`Get "http://fastify:8000/sse?rid=c106-1": read tcp 192.168.80.4:44736->192.168.80.3:8000: read: connection reset by peer`: "read tcp: connection reset by peer",
		"http 500": "http 500",
		"EOF":      "EOF",
	}
	for in, want := range cases {
		if got := errKind(in); got != want {
			t.Errorf("errKind(%q) = %q, want %q", in, got, want)
		}
	}
}
