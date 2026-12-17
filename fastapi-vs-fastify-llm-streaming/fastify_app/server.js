// Fastify relay: browser <- (SSE | WebSocket) <- this app <- streaming LLM API.
// Written the way the @fastify/sse and @fastify/websocket READMEs show it.
// No extra client-disconnect handling: the default behaviour is what the
// experiment tests.
import Fastify from 'fastify'
import sse from '@fastify/sse'
import websocket from '@fastify/websocket'

const UPSTREAM = process.env.UPSTREAM
const BODY = JSON.stringify({ model: 'fake', stream: true, messages: [{ role: 'user', content: 'hi' }] })

async function * tokens (rid, signal) {
  const r = await fetch(UPSTREAM, {
    signal,
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-request-id': rid },
    body: BODY
  })
  const dec = new TextDecoder()
  let buf = ''
  for await (const chunk of r.body) {
    buf += dec.decode(chunk, { stream: true })
    let i
    while ((i = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, i)
      buf = buf.slice(i + 1)
      if (line.startsWith('data: ')) {
        const data = line.slice(6)
        if (data === '[DONE]') return
        yield JSON.parse(data).choices[0].delta.content
      }
    }
  }
}

const app = Fastify({ logger: false })
await app.register(sse)
await app.register(websocket)

app.get('/sse', { sse: true }, async (req, reply) => {
  async function * events () {
    // plain strings go out raw (`data: tok`), the same bytes FastAPI's raw_data sends
    for await (const t of tokens(req.query.rid ?? '-')) yield t
    yield '[DONE]'
  }
  await reply.sse.send(events())
})

app.get('/ws', { websocket: true }, (socket, req) => {
  socket.on('message', async (m) => {
    for await (const t of tokens(m.toString())) socket.send(t)
    socket.send('[DONE]')
  })
})

// Follow-up check (not part of the locked hypotheses): the same WebSocket route,
// plus an AbortController that cancels the upstream fetch when the socket closes.
app.get('/ws-abort', { websocket: true }, (socket, req) => {
  const ac = new AbortController()
  socket.on('close', () => ac.abort())
  socket.on('message', async (m) => {
    try {
      for await (const t of tokens(m.toString(), ac.signal)) socket.send(t)
      socket.send('[DONE]')
    } catch (err) {
      if (err.name !== 'AbortError') throw err
    }
  })
})

await app.listen({ host: '0.0.0.0', port: 8000 })
