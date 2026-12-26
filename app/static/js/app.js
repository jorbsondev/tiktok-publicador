"use strict";
const $ = (id) => document.getElementById(id);
const mb = (n) => (n / 1048576).toFixed(1).replace(".", ",") + " MB";
const clock = (s) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");

document.addEventListener("submit", (e) => {
  const text = e.target.dataset.confirm;
  if (text && !confirm(text)) e.preventDefault();
});

document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-copy]");
  if (!button) return;
  try {
    await navigator.clipboard.writeText($(button.dataset.copy).textContent);
    button.textContent = "Copiada";
  } catch { button.textContent = "Selecione o texto e copie"; }
});

// Não troca o conteúdo enquanto alguém usa um controle dentro dele.
document.addEventListener("htmx:beforeRequest", (e) => {
  const box = e.target;
  if ((box.getAttribute("hx-trigger") || "").startsWith("every") &&
      (document.hidden || (box !== document.activeElement && box.contains(document.activeElement)))) e.preventDefault();
});

/* Formulário de publicação */
function syncCaption() {
  const field = $("caption");
  if (!field) return;
  const max = Number(field.dataset.max), used = field.value.length; // length conta unidades UTF-16, como o TikTok
  $("caption-count").textContent = `${used} de ${max}`;
  $("caption-count").classList.toggle("bad", used > max);
  $("tags").textContent = (field.value.match(/(?<![\p{L}\p{N}_])[#@][\p{L}\p{N}_.]+/gu) || []).join("  ");
}

function syncPanel() {
  const schedule = $("schedule");
  if (!schedule) return;
  const panel = $("api-panel"), consent = $("consent"), disclosure = $("disclosure");
  let ready = !panel || Boolean(consent && consent.checked), reason = "";
  if (panel && !consent) reason = "Este modo não está disponível agora.";
  if (disclosure) {
    const on = disclosure.checked, organic = $("organic"), branded = $("branded"), privacy = $("privacy");
    $("brands").hidden = !on;
    if (!on) organic.checked = branded.checked = false;
    const isBranded = on && branded.checked;
    $("brand-label").textContent = isBranded ? "Seu vídeo terá o rótulo “Parceria paga”."
      : on && organic.checked ? "Seu vídeo terá o rótulo “Conteúdo promocional”." : "";
    $("bc-policy").hidden = !isBranded;
    $("privacy-note").hidden = !isBranded;
    for (const option of privacy.options) {
      if (option.value === "SELF_ONLY") option.disabled = isBranded || option.dataset.locked === "1";
    }
    if (isBranded && privacy.value === "SELF_ONLY") privacy.value = "";
    if (on && !organic.checked && !isBranded) {
      ready = false;
      reason = "Indique se o conteúdo promove você, um terceiro ou ambos.";
    }
    if (!privacy.value) ready = false;
  }
  schedule.disabled = !ready;
  schedule.title = reason;
}

document.addEventListener("input", (e) => { if (e.target.id === "caption") syncCaption(); });
document.addEventListener("change", (e) => {
  if (e.target.id === "video-select") {
    const player = $("form-player");
    if (e.target.value) player.src = `/videos/${e.target.value}/file`; else player.removeAttribute("src");
  }
  // O consentimento vale para o conteúdo revisado; trocar o vídeo ou o texto exige confirmar de novo.
  if (["video-select", "caption"].includes(e.target.id) && $("consent")) $("consent").checked = false;
  syncPanel();
});
document.addEventListener("htmx:afterSwap", syncPanel);

/* Upload */
function setupUpload() {
  const root = $("uploader");
  if (!root) return;
  const input = $("file"), drop = $("drop"), state = $("state"), send = $("send"), abort = $("abort");
  let file = null, request = null, preview = null;

  const pick = (chosen) => {
    if (!chosen || request) return;
    file = chosen;
    if (preview) URL.revokeObjectURL(preview);
    preview = URL.createObjectURL(file);
    $("player").src = preview;
    $("preview").hidden = false;
    $("fname").textContent = `${file.name} (${mb(file.size)})`;
    $("bar").value = 0;
    $("meta").hidden = $("go").hidden = true;
    $("issues").replaceChildren();
    const tooLarge = file.size > Number(root.dataset.limit) * 1048576;
    state.textContent = tooLarge ? "O arquivo passa do limite de upload." : "Pronto para enviar.";
    send.hidden = false;
    send.disabled = tooLarge;
  };
  const finish = (text) => {
    request = null;
    state.textContent = text;
    abort.hidden = true;
    input.disabled = false;
  };
  const show = (v) => {
    const rows = [["Duração", clock(v.duration)], ["Resolução", `${v.width}×${v.height}`], ["Tamanho", mb(v.file_size)],
      ["Codec", v.codec.toUpperCase()], ["Quadros por segundo", String(v.fps).replace(".", ",")]];
    $("meta").replaceChildren(...rows.flatMap(([k, val]) => {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = k; dd.textContent = val;
      return [dt, dd];
    }));
    $("issues").replaceChildren(...v.validation_issues.map((text) => {
      const li = document.createElement("li"); li.textContent = text; return li;
    }));
    $("meta").hidden = $("go").hidden = false;
    $("go").href = `/posts/new?video_id=${v.id}`;
    send.hidden = true;
  };

  input.addEventListener("change", () => pick(input.files[0]));
  for (const name of ["dragenter", "dragover"]) drop.addEventListener(name, (e) => { e.preventDefault(); drop.classList.add("over"); });
  for (const name of ["dragleave", "drop"]) drop.addEventListener(name, (e) => { e.preventDefault(); drop.classList.remove("over"); });
  drop.addEventListener("drop", (e) => pick(e.dataTransfer.files[0]));
  abort.addEventListener("click", () => request && request.abort());
  send.addEventListener("click", () => {
    request = new XMLHttpRequest();
    request.open("POST", "/api/videos");
    request.setRequestHeader("X-CSRF-Token", root.dataset.csrf);
    request.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (e) => {
      const percent = Math.floor(e.loaded / e.total * 100);
      $("bar").value = percent;
      state.textContent = percent < 100 ? `Enviando: ${percent}%` : "Analisando o vídeo…";
    };
    request.onload = () => {
      let body = {};
      const ok = request.status === 200;
      try { body = JSON.parse(request.responseText); } catch { /* resposta do proxy */ }
      finish(ok ? "Vídeo cadastrado." : body.detail || `O envio falhou (HTTP ${request.status}).`);
      if (ok) show(body); else send.disabled = false;
    };
    request.onerror = () => { finish("A conexão caiu. Tente de novo."); send.disabled = false; };
    request.onabort = () => { finish("Envio interrompido."); send.disabled = false; };
    send.disabled = input.disabled = true;
    abort.hidden = false;
    request.send(file);
  });
}

document.addEventListener("DOMContentLoaded", () => { syncCaption(); syncPanel(); setupUpload(); });
