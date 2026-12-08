import fs from 'node:fs/promises';
import path from 'node:path';
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const job = JSON.parse(Buffer.concat(chunks).toString());
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function wait(fn, ms) {
    const end = Date.now() + ms;
    do {
        const found = await fn();
        if (found) return found;
        await sleep(250);
    } while (Date.now() < end);
}
async function run() {
    const tab = await wait(async () => {
        try {
            const file = await fs.readFile(path.join(job.perfil, 'DevToolsActivePort'), 'utf8');
            const port = Number(file.split(/\r?\n/)[0]);
            const tabs = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json();
            return tabs.find(t => t.type === 'page' && new URL(t.url).origin === 'https://web.whatsapp.com' && (!job.aba || t.id === job.aba));
        } catch { return null; }
    }, 12000);
    if (!tab) throw Error('Não consegui acessar a janela do WhatsApp Web do JARVIS.');
    const ws = new WebSocket(tab.webSocketDebuggerUrl);
    await new Promise((resolve,reject) => { ws.onopen=resolve; ws.onerror=reject; });
    let id=0;
    const calls=new Map();
    ws.onmessage = ({data}) => {
        const r=JSON.parse(data), pending=calls.get(r.id);
        if (pending) { calls.delete(r.id); r.error ? pending.reject(Error(r.error.message)) : pending.resolve(r.result); }
    };
    function call(method,params) {
        return new Promise((resolve,reject) => { calls.set(++id,{resolve,reject}); ws.send(JSON.stringify({id,method,params})); });
    }
    async function page(action) {
        const r=await call('Runtime.evaluate',{expression:'('+dom.toString()+')('+[action,job.contato,job.texto].map(x=>JSON.stringify(x)).join(',')+')',returnByValue:true});
        if (r.exceptionDetails) throw Error('O WhatsApp mudou de tela durante a operação.');
        return r.result.value;
    }
    // Todas as consultas e cliques ficam restritos à página oficial e à conversa conferida.
    function dom(action,name,text) {
        if (location.origin !== 'https://web.whatsapp.com') return false;
        const fold=s=>s.trim().toLocaleLowerCase();
        const main=document.querySelector('#main'), side=document.querySelector('#side');
        const active=[...(main?.querySelectorAll('header [title]') || [])].some(e=>fold(e.title)===fold(name));
        const edit=main?.querySelector('footer [contenteditable=true]');
        const search=side?.querySelector('[contenteditable=true]');
        if(action==='ready') return !!side;
        if(action==='active') return active && !!edit;
        if(action==='search') {
            if(!search) return false;
            search.focus(); document.execCommand('selectAll'); return document.execCommand('insertText',false,name);
        }
        if(action==='select') {
            const matches=[...document.querySelectorAll('#pane-side [title]')].filter(e=>fold(e.title)===fold(name));
            if(matches.length!==1) return false;
            matches[0].click(); return true;
        }
        if(!active || !edit) return false;
        if(action==='fill') {
            if(edit.innerText.trim()===text) return true;
            if(edit.innerText.trim()) throw Error('outro rascunho');
            edit.focus(); return document.execCommand('insertText',false,text);
        }
        if(action==='verified') return edit.innerText.trim()===text;
        const outgoing=()=>[...main.querySelectorAll('.message-out')].filter(e=>[...e.querySelectorAll('.selectable-text')].some(n=>n.innerText.trim()===text)).map(e=>e.closest('[data-id]')?.getAttribute('data-id')).filter(Boolean);
        if(action==='ids') return outgoing();
        if(action==='send' && edit.innerText.trim()===text) {
            const icon=main.querySelector('footer [data-icon="send"], footer [data-icon="wds-ic-send-filled"]');
            const button=icon?.closest('button,[role=button]');
            if(button) { button.click(); return true; }
        }
        return false;
    }
    try {
        if(job.acao==='preparar') {
            if(!await wait(()=>page('ready'),20000)) throw Error('Abra Aparelhos conectados no celular, vincule o WhatsApp Web pelo QR e repita o pedido.');
            if(!await page('active')) {
                if(!await page('search') || !await wait(()=>page('select'),6000) || !await wait(()=>page('active'),5000))
                    throw Error('Não identifiquei uma única conversa com esse nome. Abra a conversa desejada na janela do WhatsApp Web do JARVIS e repita.');
            }
            if(!await page('fill') || !await wait(()=>page('verified'),3000)) throw Error('Não consegui conferir o rascunho na conversa.');
            return {ok:true,aba:tab.id};
        }
        const before=await page('ids');
        if(!Array.isArray(before) || !await page('send')) throw Error('A conversa, o texto ou o botão Enviar mudou. Não enviei.');
        const seen=await wait(async()=>{const ids=await page('ids');return Array.isArray(ids)&&ids.some(i=>!before.includes(i));},5000);
        return {msg:seen?'A mensagem apareceu entre as enviadas para '+job.contato+'.':'Cliquei uma vez em Enviar. Não consegui confirmar o resultado na conversa.'};
    } finally { ws.close(); }
}
try { console.log(JSON.stringify(await run())); }
catch(e) { console.log(JSON.stringify({ok:false,msg:e.message})); }
