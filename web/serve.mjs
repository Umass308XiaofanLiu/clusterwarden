// Local preview of the board page, without Cloudflare and without a sign-in. Only for your own machine.
//
//   node web/serve.mjs BUILT_WORKER_FOLDER PAYLOAD_JSON [PORT]
//
// It answers on 127.0.0.1 with the same Worker that is deployed; the payload file stands for the KV value.
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const [folder, payload, port = '8787'] = process.argv.slice(2);
if (!folder || !payload) {
  console.error('usage: node web/serve.mjs BUILT_WORKER_FOLDER PAYLOAD_JSON [PORT]');
  process.exit(2);
}
const worker = (await import(pathToFileURL(path.resolve(folder, 'worker.mjs')).href)).default;
const env = { BOARD_HOST: 'board.example', ACCESS_AUD: 'local-preview', BOARD_KV: { get: async () => fs.readFileSync(payload, 'utf8') } };
const ctx = { access: { aud: 'local-preview' } };

const server = http.createServer(async (req, res) => {
  const reply = await worker.fetch(new Request('https://board.example' + req.url, { method: req.method }), env, ctx);
  res.writeHead(reply.status, Object.fromEntries(reply.headers));
  res.end(await reply.text());
});
server.listen(Number(port), '127.0.0.1', () => console.log(`http://127.0.0.1:${server.address().port}/`));
