// Deploy with --no-verify-jwt. Authenticate with the workspace sync code before any storage access.
const url = Deno.env.get("SUPABASE_URL")!
const serverKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!
const headers = {apikey: serverKey, Authorization: "Bearer " + serverKey}
const limit = 6 * 1024 * 1024

export async function handle(req: Request): Promise<Response> {
  const stop = (status: number) => new Response(null, {status})
  const id = new URL(req.url).pathname.split("/").pop()!
  const code = req.headers.get("x-catalogue-code")
  if (!code || !/^[a-f0-9]{64}$/.test(code) || !/^[a-f0-9]{64}$/.test(id)) return stop(403)
  if (!["GET","PUT"].includes(req.method)) return stop(405)
  const auth = await fetch(url+"/rest/v1/rpc/catalogue_sync", {
    method:"POST", headers:{apikey:req.headers.get("apikey") || "", "Content-Type":"application/json"},
    body:JSON.stringify({p_key:code,p_op:"ping",p_project:id,p_data:[]})
  })
  if (!auth.ok || (await auth.json()).ok !== true) return stop(403)
  const path = url+"/storage/v1/object/catalogue-assets/"+id
  if (req.method === "GET") {
    const res = await fetch(path,{headers})
    return res.ok ? new Response(res.body,{headers:{"Cache-Control":"private, no-store","Content-Type":"application/octet-stream"}}) : stop(res.status)
  }
  if (!req.body || Number(req.headers.get("content-length")) > limit) return stop(413)
  const buffer = new Uint8Array(limit)
  let n=0
  for await (const bytes of req.body) {
    if (n+bytes.length > limit) return stop(413)
    buffer.set(bytes,n)
    n+=bytes.length
  }
  const body=buffer.subarray(0,n)
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",body)),b=>b.toString(16).padStart(2,"0")).join("")
  if (!n || hash !== id) return stop(400)
  const res = await fetch(path,{method:"POST",headers:{...headers,"Content-Type":"application/octet-stream","x-upsert":"false"},body})
  if (res.ok) return stop(201)
  const error=await res.json().catch(()=>({}))
  return stop(error.error==="Duplicate" || error.code==="KeyAlreadyExists" ? 409 : res.status)
}

Deno.serve(handle)
