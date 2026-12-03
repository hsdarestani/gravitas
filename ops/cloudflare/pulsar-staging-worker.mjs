// Staging-only inference transport for the existing Pulsar Model Gateway.
// The STRATO stage holds the private key; this Worker receives only its public key.
const encoder = new TextEncoder();
const maxBytes = 65536;
const replies = (status, data) => Response.json(data, {
  status, headers: {"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"}
});
const reject = (status, code) => replies(status, {success:false, errors:[{code}]});
const b64 = (value) => Uint8Array.from(atob(value), c => c.charCodeAt(0));
let keyPromise, lastKey;
const seen = new Map();

async function verify(request, env) {
  const stamp = request.headers.get("X-Pulsar-Timestamp") || "";
  const sig = request.headers.get("X-Pulsar-Signature") || "";
  const now = Math.floor(Date.now()/1000);
  if (!/^\d{10}$/.test(stamp) || Math.abs(now-Number(stamp))>30 ||
      !/^[A-Za-z0-9+/]{86}==$/.test(sig)) return null;
  const length = request.headers.get("Content-Length");
  if (length && (!/^\d+$/.test(length) || Number(length)>maxBytes)) return null;
  if (!request.body) return null;
  const reader = request.body.getReader(), chunks=[];
  let size=0;
  try {
    for (;;) {
      const {value,done}=await reader.read();
      if(done)break;
      size+=value.length;
      if(size>maxBytes){await reader.cancel();return null;}
      chunks.push(value);
    }
  } finally {reader.releaseLock();}
  const raw=new Uint8Array(size);
  let offset=0;
  for(const chunk of chunks){raw.set(chunk,offset);offset+=chunk.length;}
  const prefix=encoder.encode(stamp+"\n");
  const signed=new Uint8Array(prefix.length+raw.length);
  signed.set(prefix);signed.set(raw,prefix.length);
  if(lastKey!==env.PULSAR_STAGE_PUBLIC_KEY){
    lastKey=env.PULSAR_STAGE_PUBLIC_KEY;
    keyPromise=crypto.subtle.importKey("spki",b64(lastKey),{name:"Ed25519"},false,["verify"]);
  }
  if(!await crypto.subtle.verify("Ed25519",await keyPromise,b64(sig),signed))return null;
  const data=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(raw));
  if(!data || !/^[a-f0-9]{32}$/.test(data.nonce||""))return null;
  // Best-effort same-isolate replay defense; the actual request budget is
  // reserved atomically on the staging server before signing.
  for(const [nonce,expires] of seen) if(expires<now)seen.delete(nonce);
  if(seen.has(data.nonce)||seen.size>=256)return null;
  seen.set(data.nonce,now+61);
  return data;
}

export default {
  async fetch(request,env) {
    const url=new URL(request.url);
    if(request.method!=="POST"||url.pathname!=="/v1/run"||url.search)
      return reject(404,404);
    let data;
    try{data=await verify(request,env);}catch{return reject(401,401);}
    if(!data)return reject(401,401);
    let models;
    try{models=JSON.parse(env.PULSAR_STAGE_MODELS);}catch{return reject(503,503);}
    if(!Array.isArray(models)||!models.includes(data.model)||
       (!data.model.startsWith("@cf/")&&env.PULSAR_STAGE_ALLOW_THIRD_PARTY!=="1"))
      return reject(400,400);
    if(!Array.isArray(data.messages)||data.messages.length!==2||
       data.messages[0]?.role!=="system"||data.messages[1]?.role!=="user"||
       data.messages.some(m=>typeof m.content!=="string"||!m.content.trim())||
       !Number.isInteger(data.max_tokens)||data.max_tokens<1||data.max_tokens>2400||
       !Number.isFinite(data.temperature)||data.temperature<0||data.temperature>1)
      return reject(400,400);
    try {
      const result=await env.AI.run(data.model,{
        messages:data.messages.map(m=>({role:m.role,content:m.content})),
        max_tokens:data.max_tokens,temperature:data.temperature,
        ...(data.model === "@cf/google/gemma-4-26b-a4b-it" ? {chat_template_kwargs:{enable_thinking:false}} : {})
      },{gateway:{id:"default",skipCache:true,collectLog:false}});
      const first=result?.choices?.[0];
      const answer=first?.message?.content||result?.response;
      if(typeof answer!=="string"||!answer.trim())return reject(502,10001);
      const usage=result.usage||{};
      return replies(200,{success:true,result:{
        response:answer,
        choices:[{message:{content:answer},finish_reason:first?.finish_reason||"stop"}],
        usage:{prompt_tokens:Number(usage.prompt_tokens)||0,completion_tokens:Number(usage.completion_tokens)||0}
      }});
    } catch (error) {
      // Only safe diagnostics; never disclose user prompts or upstream credentials.
      const quota=Number(error?.code)===4006||/\b4006\b/.test(String(error?.message||""));
      const code=Number(error?.code);
      return reject(quota?429:502,quota?4006:(Number.isInteger(code)&&code>=1000&&code<=99999?code:10002));
    }
  }
};
