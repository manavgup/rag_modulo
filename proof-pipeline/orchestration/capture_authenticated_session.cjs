'use strict';
// Real application-to-IdP authorization-code flow. No token generation, mock
// login, DB bypass, app credentials in screenshots, or network beyond the
// designated private local staging app and its genuine disposable IdP.
const fs=require('node:fs');
const assert=require('node:assert/strict');
const ORIGIN='http://localhost:3000';
const IDP='http://idp.rag-proof.test:8180';
function readPrivate(path){
  const st=fs.lstatSync(path); assert(st.isFile()&&!st.isSymbolicLink()&&(st.mode&0o077)===0,'Private regular mode-0600 input required');
  return JSON.parse(fs.readFileSync(path,'utf8'));
}
function writePrivate(path,value){
  fs.writeFileSync(path,JSON.stringify(value,null,2),{flag:'wx',mode:0o600});
}
function expiry(token){
  assert(typeof token==='string'&&token.split('.').length===3,'Real app session required');
  const p=JSON.parse(Buffer.from(token.split('.')[1],'base64url').toString('utf8'));
  assert.equal(p.iss,'rag-modulo','Expected application issuer');
  assert(Number.isFinite(p.exp)&&p.exp>0,'Session expiry missing');
  return p.exp*1000;
}
function shortSession(token,now=Date.now()){
  const expires=expiry(token);
  assert(expires>now&&expires-now<=180000,'Expected actual short-lived IdP session');
  return expires;
}
function longSession(token,deadline,now=Date.now()){
  assert(Number.isFinite(deadline)&&deadline>now&&deadline-now<=3*3600000,'Exact approved deadline required');
  assert(expiry(token)>deadline,'Session cannot cover approved run');
}
async function realLogin(playwright,credential){
  assert.equal(credential.issuer,IDP+'/realms/rag-proof');
  assert.equal(credential.email,'rag-proof@example.com');
  const browser=await playwright.chromium.launch({headless:true});
  try{
    const ctx=await browser.newContext();
    await ctx.route('**/*',async route=>{
      const url=new URL(route.request().url());
      if([ORIGIN,IDP].includes(url.origin))return route.continue();
      return route.abort();
    });
    const page=await ctx.newPage();
    await page.goto(ORIGIN+'/api/auth/login',{waitUntil:'domcontentloaded',timeout:30000});
    assert.equal(new URL(page.url()).origin,IDP,'Unexpected IdP redirect');
    await page.locator('#username').fill(credential.username);
    await page.locator('#password').fill(credential.password);
    await page.locator('#kc-login').click();
    await page.waitForURL(u=>u.origin===ORIGIN,{timeout:30000});
    await page.waitForFunction(()=>typeof localStorage.getItem('access_token')==='string',null,{timeout:30000});
    const token=await page.evaluate(()=>localStorage.getItem('access_token'));
    const resp=await ctx.request.get(ORIGIN+'/api/auth/userinfo',{headers:{Authorization:'Bearer '+token}});
    assert.equal(resp.status(),200,'Actual app userinfo verification failed');
    const user=await resp.json();
    assert.equal(user.email,credential.email,'Unexpected authenticated user');
    assert(!user.access_token,'Unexpected test bypass');
    return {token,email:user.email};
  }finally{await browser.close();}
}
async function cli(){
  const mode=process.argv[2];
  assert(['short','long'].includes(mode),'Use short or long');
  const cred=readPrivate(process.env.RAG_PROOF_LOGIN_FILE);
  // Resolve Playwright from actual locked #856 frontend dependency directory.
  const playwright=require(require.resolve('@playwright/test',{paths:[process.env.RAG_PROOF_FRONTEND_DIR]}));
  const {token}=await realLogin(playwright,cred);
  if(mode==='short'){
    const expires=shortSession(token);
    await new Promise(resolve=>setTimeout(resolve,Math.max(0,expires-Date.now()+1500)));
    assert(expiry(token)<Date.now(),'Genuine app session must expire');
    writePrivate(process.env.RAG_PROOF_EXPIRED_SESSION_FILE,{token});
    console.log('Actual short application session acquired and expired; token retained privately only.');
  }else{
    longSession(token,Number(process.env.RAG_CLOUD_TEST_DEADLINE_EPOCH_MS));
    const expired=readPrivate(process.env.RAG_PROOF_EXPIRED_SESSION_FILE).token;
    assert(expiry(expired)<Date.now()&&expired!==token,'Genuine previous expired app session required');
    // Existing repository known test credential is provided by the authorized
    // local operator; no such value is hardcoded or printed here.
    const known=readPrivate(process.env.RAG_PROOF_KNOWN_TEST_CREDENTIAL_FILE).token;
    assert(typeof known==='string'&&known&&known!==token&&known!==expired);
    const jwt=token.split('.');
    const bad=[jwt[0],jwt[1],(jwt[2][0]==='a'?'b':'a')+jwt[2].slice(1)].join('.');
    const request=await playwright.request.newContext({baseURL:ORIGIN});
    const denied=[];
    try {
      for(const candidate of [null,bad,known,expired]){
        const r=await request.get('/api/collections',{headers:candidate?{Authorization:'Bearer '+candidate}:{},maxRedirects:0,failOnStatusCode:false,timeout:15000});
        denied.push(r.status());
      }
      assert(denied.every(x=>x===401||x===403),'All four protected-route controls must deny');
    }finally{await request.dispose();}
    const tree=process.env.RAG_PROOF_PRODUCT_TREE;
    const digest=process.env.RAG_PROOF_IDP_IMAGE_DIGEST;
    assert.match(tree,/^[0-9a-f]{40}$/);assert.match(digest,/^[0-9a-f]{64}$/);
    writePrivate(process.env.RAG_PROOF_IDP_EVIDENCE,{result:'ACTUAL_IDP_LOGIN_AND_DENIALS_VERIFIED',product_tree:tree,idp_image_digest:digest,negative_http_statuses:denied,positive_userinfo_status:200,bypass:false});
    writePrivate(process.env.RAG_CLOUD_STORAGE_STATE,{cookies:[],origins:[{origin:ORIGIN,localStorage:[{name:'access_token',value:token}]}]});
    writePrivate(process.env.RAG_CLOUD_NEGATIVE_TOKENS_FILE,[{kind:'known_test_credential',token:known},{kind:'expired_session',token:expired}]);
    console.log('Actual fresh app session verified privately; negative controls still must pass #856 before mutation.');
  }
}
module.exports={expiry,shortSession,longSession};
if(require.main===module)cli().catch(()=>{console.error('PRIVATE_LOGIN_BLOCKED: real IdP/app login, token lifetime or approved inputs could not be verified');process.exitCode=1;});
