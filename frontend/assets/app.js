const body=document.body;
body.classList.toggle('dark',localStorage.theme==='dark');
document.querySelector('#theme')?.addEventListener('click',()=>localStorage.theme=body.classList.toggle('dark')?'dark':'light');
document.querySelector('#menu')?.addEventListener('click',()=>body.classList.toggle('open'));
document.querySelector('.desk')?.addEventListener('click',e=>{if(e.target.id!=='menu')body.classList.remove('open')});
document.querySelector('#print')?.addEventListener('click',()=>window.print());
for(const btn of document.querySelectorAll('.alert-close'))btn.addEventListener('click',()=>btn.closest('.alert')?.remove());
for(const btn of document.querySelectorAll('[data-mark-all]'))btn.addEventListener('click',()=>{const v=btn.dataset.markAll;document.querySelectorAll('#attendance-form input[type="radio"][value="'+v+'"]').forEach(r=>r.checked=true);});
const timer=document.querySelector('[data-countdown]');
if(timer){let secs=parseInt(timer.dataset.countdown,10)||0;const tick=()=>{const m=Math.floor(secs/60),s=secs%60;timer.textContent=m+':'+String(s).padStart(2,'0');if(secs<=0){timer.textContent='Time up';return;}secs-=1;setTimeout(tick,1000);};tick();}
const pollCard=document.querySelector('[data-poll-draft]');
if(pollCard){const id=pollCard.dataset.pollDraft,st=pollCard.querySelector('[data-poll-status]'),out=pollCard.querySelector('[data-poll-output]');const poll=()=>{fetch('/ai-draft/'+id+'/status/',{credentials:'same-origin'}).then(r=>r.json()).then(d=>{if(st)st.textContent=d.status;if(d.status==='done'){if(out)out.textContent=d.output;if(st){st.className='badge badge-ok';st.textContent='Ready';}return;}if(d.status==='failed'){if(out)out.textContent=d.error||'Failed';if(st){st.className='badge badge-bad';st.textContent='Failed';}return;}setTimeout(poll,2000);}).catch(()=>setTimeout(poll,4000));};setTimeout(poll,1500);}
if(location.hash==='#add' && document.querySelector('#add'))document.querySelector('#add').open=true;
const paths={Billing:'M5 3h14v18l-4-2-3 2-3-2-4 2z M8 8h8 M8 12h6',Overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',Students:'M3 21v-3q0-5 6-5t6 5v3 M9 3a4 4 0 1 0 .01 0 M16 4q6 3 0 7 M18 14q4 1 3 7',Batches:'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5',Enquiries:'M4 4h16v12H7l-3 3z M8 8h8 M8 12h5',Attendance:'M4 4h16v17H4z M8 2v4 M16 2v4 M4 9h16 M8 14l3 3 5-5',Fees:'M3 5h18v14H3z M3 10h18 M7 15h3',Classroom:'M12 6Q6 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',Practice:'M4 20l1-5L17 3l4 4L9 19z M14 6l4 4',Exams:'M9 5h11 M9 12h11 M9 19h11 M4 5h.01 M4 12h.01 M4 19h.01',Accounts:'M12 3a4 4 0 1 0 .01 0 M4 21q0-7 8-7t8 7z','AI Studio':'M10 3Q10 12 2 13q8 1 8 9 1-8 9-9-8-1-9-10 M19 2v6 M16 5h6'};
for(const el of document.querySelectorAll('[data-icon]'))el.innerHTML='<svg width="19" height="19" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" fill="none"><path d="'+paths[el.dataset.icon]+'"/></svg>';
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js');
