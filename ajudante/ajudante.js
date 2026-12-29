// Ajudante dos Cortes Roblox: roda no SEU computador, baixa pela sua internet os vídeos que o painel pediu e entrega na VPS.
// Ele só aceita do painel o código de 11 letras de um vídeo do YouTube: nada que vem de lá é executado.
const PASTA = Deno.args[0];
const { painel, chave } = JSON.parse(Deno.readTextFileSync(`${PASTA}/config.json`));
const YTDLP = PASTA + (Deno.build.os === "windows" ? "\\yt-dlp.exe" : "/yt-dlp");
const PEDACO = 4 * 1024 * 1024;
const VERSAO = "2";
const UMA_VEZ = Deno.args[1] === "uma-vez";
const espera = (s) => new Promise((r) => setTimeout(r, s * 1000));
const diga = (t) => console.log(`${new Date().toLocaleString("pt-BR")}  ${t}`);

async function chamar(caminho, opcoes = {}) {
  const r = await fetch(`${painel}/ajudante/${caminho}`, { ...opcoes, headers: { "X-Ajudante": chave, "X-Versao": VERSAO }, signal: AbortSignal.timeout(300000) });
  if (r.status === 401) throw new Error("o painel não reconheceu este ajudante. Copie o comando de instalação de novo no painel.");
  if (!r.ok && r.status !== 409) throw Object.assign(new Error(`o painel respondeu ${r.status}`), { status: r.status });
  return await r.json();
}

// a cada 3 segundos conta ao painel em que pé está (e assim ele também sabe que o computador continua ligado)
const andamento = { etapa: "video", pct: 0 };
function contar(id) {
  let ocupado = false;
  const avisar = async () => {
    if (ocupado) return;
    ocupado = true;
    try {
      await chamar(`${id}/progresso?etapa=${andamento.etapa}&pct=${andamento.pct}`, { method: "POST" });
    } catch { /* é só um aviso: o download continua */ }
    ocupado = false;
  };
  avisar();
  return setInterval(avisar, 3000);
}

async function ytdlp(...args) {
  const proc = new Deno.Command(YTDLP, { args, stdout: "piped", stderr: "piped" }).spawn();
  const erros = new Response(proc.stderr).text();
  let resto = "";
  for await (const pedaco of proc.stdout.pipeThrough(new TextDecoderStream())) {
    const linhas = (resto + pedaco).split(/[\r\n]+/);
    resto = linhas.pop();
    for (const l of linhas) {
      const m = l.match(/^QUANTO (\d+) (\S+) (\S+)/); // baixados, total, total estimado
      const total = m && (parseFloat(m[2]) || parseFloat(m[3]));
      if (total) andamento.pct = Math.min(100, Math.round(100 * m[1] / total));
    }
  }
  const p = await proc.status, texto = await erros;
  return p.success ? "" : (texto.split("\n").filter((l) => l.startsWith("ERROR")).pop() || texto.slice(-300) || `código ${p.code}`);
}

const achar = (dir, nome) => {
  for (const f of Deno.readDirSync(dir)) if (f.name.startsWith(`${nome}.`) && !/\.(part|ytdl)$/.test(f.name)) return `${dir}/${f.name}`;
};

// vídeo e som vêm separados; quem junta é a VPS (assim você não precisa instalar mais nada)
async function baixar(yt, dir) {
  const comum = ["--ignore-config", "--no-playlist", "--no-warnings", "--fixup", "never", "--socket-timeout", "30",
    "--js-runtimes", `deno:${Deno.execPath()}`, "--quiet", "--progress", "--newline", "--progress-template",
    "download:QUANTO %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s"];
  Object.assign(andamento, { etapa: "video", pct: 0 });
  const url = `https://www.youtube.com/watch?v=${yt}`;
  const erro = await ytdlp(...comum, "-f", "bv[height<=1080][vcodec^=avc1]/bv[height<=1080]/b[height<=1080]/b", "-o", `${dir}/video.%(ext)s`, "--", url);
  if (erro) return erro;
  Object.assign(andamento, { etapa: "audio", pct: 0 });
  const som = await ytdlp(...comum, "-f", "ba[ext=m4a]/ba", "-o", `${dir}/audio.%(ext)s`, "--", url);
  return som && !/format is not available/i.test(som) ? som : ""; // alguns vídeos já trazem o som junto
}

async function enviar(id, parte, arquivo, feitos, tudo) {
  const total = Deno.statSync(arquivo).size;
  using f = Deno.openSync(arquivo);
  let pos = 0, falhas = 0;
  while (pos < total) {
    const bloco = new Uint8Array(Math.min(PEDACO, total - pos));
    f.seekSync(pos, Deno.SeekMode.Start);
    for (let n = 0; n < bloco.length;) n += f.readSync(bloco.subarray(n)) ?? bloco.length;
    try {
      pos = (await chamar(`${id}/${parte}?pos=${pos}`, { method: "PUT", body: bloco })).pos;
      falhas = 0;
      andamento.pct = Math.round(100 * (feitos + pos) / tudo);
    } catch (e) {
      if (e.status === 404 || ++falhas > 20) throw e; // 404 = você apagou o vídeo no painel
      await espera(Math.min(30, 2 * falhas));
    }
  }
  return total;
}

async function trabalhar() {
  const t = await chamar("tarefa");
  if (!t.id) return false;
  if (!Number.isInteger(t.id) || !/^[\w-]{11}$/.test(t.yt)) throw new Error("pedido estranho do painel, ignorei");
  const dir = `${PASTA}/baixando`;
  try { Deno.removeSync(dir, { recursive: true }); } catch { /* não existia */ }
  Deno.mkdirSync(dir, { recursive: true });
  diga(`Baixando ${t.yt}`);
  const relogio = contar(t.id);
  try {
    await entregar(t, dir);
  } finally {
    clearInterval(relogio);
  }
  Deno.removeSync(dir, { recursive: true });
  return true;
}

async function entregar(t, dir) {
  let erro = await baixar(t.yt, dir);
  if (erro && !/private|unavailable|removed|not a bot/i.test(erro)) { // o YouTube muda sempre: atualiza o baixador e tenta de novo
    await ytdlp("-U");
    erro = await baixar(t.yt, dir);
  }
  const video = achar(dir, "video"), audio = achar(dir, "audio");
  const dados = new FormData();
  if (erro || !video) {
    dados.append("texto", erro || "o arquivo não chegou");
    await chamar(`${t.id}/erro`, { method: "POST", body: dados });
    diga(`Não deu: ${erro}`);
  } else {
    diga("Entregando na VPS");
    const quanto = Deno.statSync(video).size, tudo = quanto + (audio ? Deno.statSync(audio).size : 0);
    Object.assign(andamento, { etapa: "entregando", pct: 0 });
    dados.append("video", await enviar(t.id, "video", video, 0, tudo));
    dados.append("audio", audio ? await enviar(t.id, "audio", audio, quanto, tudo) : 0);
    const r = await chamar(`${t.id}/fim`, { method: "POST", body: dados });
    diga(r.erro ? `A VPS recusou: ${r.erro}` : "Entregue ✅");
  }
}

diga(`Ajudante ligado, falando com ${painel}`);
let ultimo = "";
while (true) {
  try {
    const fez = await trabalhar();
    if (ultimo) diga("Voltou a falar com o painel ✅");
    ultimo = "";
    if (fez && !UMA_VEZ) continue;
  } catch (e) {
    if (e.message !== ultimo) diga(`Problema: ${e.message}`);
    ultimo = e.message;
    if (UMA_VEZ) Deno.exit(1);
  }
  if (UMA_VEZ) break;
  await espera(60);
}
