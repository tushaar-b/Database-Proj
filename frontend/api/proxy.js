import { createHmac } from 'node:crypto';
import { isIP } from 'node:net';

const backend = 'https://intellivest-backend-3w34.onrender.com';
const readMethods = new Set(['GET', 'HEAD', 'OPTIONS']);
const forwardedHeaders = ['accept', 'content-type', 'cookie', 'origin', 'x-csrf-token'];

function error(status, detail) {
  return Response.json({ detail }, { status, headers: { 'Cache-Control': 'no-store' } });
}

export default {
  async fetch(request) {
    const incoming = new URL(request.url);
    const rewrittenPaths = incoming.searchParams.getAll('__intellivest_path');
    let path;
    try {
      if (rewrittenPaths.length > 1) return error(400, 'Invalid API path');
      if (!rewrittenPaths.length && !incoming.pathname.startsWith('/api/')) {
        return error(404, 'Invalid API path');
      }
      path = rewrittenPaths[0] ?? decodeURIComponent(incoming.pathname.slice(4));
    } catch {
      return error(400, 'Invalid API path');
    }
    if (!/^\/[\w./-]*$/.test(path) || path.includes('//') || path.split('/').some(part => part === '.' || part === '..')) {
      return error(400, 'Invalid API path');
    }

    const origin = request.headers.get('origin');
    const readOnly = readMethods.has(request.method);
    if (!readOnly && origin !== incoming.origin) return error(403, 'Request origin is not allowed');

    const headers = new Headers();
    for (const key of forwardedHeaders) {
      const value = request.headers.get(key);
      if (value !== null) headers.set(key, value);
    }
    if (path === '/auth/login' && request.method === 'POST') {
      const ip = request.headers.get('x-forwarded-for');
      const secret = process.env.INTELLIVEST_PROXY_SECRET;
      if (!secret || !/^[a-f0-9]{64}$/.test(secret) || !ip || !isIP(ip) || ip.includes('%')) {
        return error(503, 'Login proxy unavailable');
      }
      const timestamp = String(Math.floor(Date.now() / 1000));
      const signature = createHmac('sha256', secret).update(`login-v1\n${timestamp}\n${ip}`).digest('hex');
      headers.set('x-intellivest-login-identity', `${timestamp};${ip};${signature}`);
    }

    incoming.searchParams.delete('__intellivest_path');
    const target = new URL(backend);
    target.pathname = path;
    target.search = incoming.search;
    try {
      const upstream = await fetch(target, {
        method: request.method,
        headers,
        body: readOnly ? undefined : await request.arrayBuffer(),
        redirect: 'manual',
      });
      if (upstream.status >= 300 && upstream.status < 400) return error(502, 'Unexpected API redirect');
      const responseHeaders = new Headers({ 'Cache-Control': 'no-store' });
      for (const name of ['content-type', 'retry-after']) {
        const value = upstream.headers.get(name);
        if (value !== null) responseHeaders.set(name, value);
      }
      for (const cookie of upstream.headers.getSetCookie()) responseHeaders.append('Set-Cookie', cookie);
      return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
    } catch {
      return error(502, 'The IntelliVest API could not be reached');
    }
  },
};
