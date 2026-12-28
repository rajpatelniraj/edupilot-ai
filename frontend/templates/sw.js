self.addEventListener('fetch',e=>{
 if(e.request.mode==='navigate' && e.request.method==='GET')
 e.respondWith(fetch(e.request).catch(()=>new Response("EduPilot is offline. Reconnect and reload to access your institute.",{headers:{"Content-Type":"text/plain"}})));
});
