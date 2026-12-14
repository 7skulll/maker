const state = {
  projectId: null,
  assets: [],
  jobId: null,
  pollTimer: null,
};

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error?.message || data.detail || `HTTP ${res.status}`);
  return data;
}

async function refreshProjects() {
  const data = await api("/v1/projects");
  const sel = document.getElementById("projectSelect");
  sel.innerHTML = "";
  for (const p of data.projects) {
    const opt = document.createElement("option");
    opt.value = p.project_id;
    opt.textContent = `${p.name} (${p.project_id})`;
    sel.appendChild(opt);
  }
  if (!state.projectId && data.projects.length > 0) {
    state.projectId = data.projects[0].project_id;
  }
  if (state.projectId) {
    sel.value = state.projectId;
    await refreshAssets();
    await refreshProfiles();
  }
}

async function refreshProfiles() {
  if (!state.projectId) return;
  const data = await api(`/v1/projects/${state.projectId}/profiles`);
  const sel = document.getElementById("profileSelect");
  if (!sel) return;
  sel.innerHTML = '<option value="">不使用画像</option>';
  for (const p of data.profiles || []) {
    const opt = document.createElement("option");
    opt.value = p.name;
    opt.textContent = `${p.name} (完整度 ${p.filled_count}/${p.total_count})`;
    sel.appendChild(opt);
  }
}

async function refreshAssets() {
  if (!state.projectId) return;
  const data = await api(`/v1/projects/${state.projectId}/assets`);
  state.assets = data.assets;
  const ul = document.getElementById("assetList");
  ul.innerHTML = "";
  for (const a of state.assets) {
    const li = document.createElement("li");
    li.innerHTML = `<span><b>${a.filename}</b> (${a.media_kind}, ${a.role_hint || "auto"})</span><code>${a.asset_id}</code>`;
    ul.appendChild(li);
  }
}

document.getElementById("projectSelect").addEventListener("change", async (e) => {
  state.projectId = e.target.value;
  await refreshAssets();
  await refreshProfiles();
});

document.getElementById("createProfileBtn").addEventListener("click", async () => {
  if (!state.projectId) return alert("请先创建或选择项目");
  const name = document.getElementById("newProfileName").value.trim();
  if (!name) return alert("请输入画像名称");
  await api(`/v1/projects/${state.projectId}/profiles`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  document.getElementById("newProfileName").value = "";
  await refreshProfiles();
  document.getElementById("profileSelect").value = name;
});

document.getElementById("createProjectBtn").addEventListener("click", async () => {
  const name = document.getElementById("newProjectName").value.trim() || "演示项目";
  const proj = await api("/v1/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  state.projectId = proj.project_id;
  document.getElementById("newProjectName").value = "";
  await refreshProjects();
});

document.getElementById("uploadAssetBtn").addEventListener("click", async () => {
  if (!state.projectId) return alert("请先创建或选择项目");
  const fileInput = document.getElementById("assetFile");
  if (!fileInput.files.length) return alert("请选择文件");
  const fd = new FormData();
  fd.append("file", fileInput.files[0]);
  fd.append("role_hint", document.getElementById("assetRole").value);
  await api(`/v1/projects/${state.projectId}/assets`, { method: "POST", body: fd });
  fileInput.value = "";
  await refreshAssets();
});

document.getElementById("submitJobBtn").addEventListener("click", async () => {
  if (!state.projectId) return alert("请先创建项目");
  const outputs = [];
  if (document.getElementById("outVideo").checked) {
    outputs.push({ output_id: "video", kind: "short_video", width_px: 1080, height_px: 1920, target_duration_ms: 10000, fps: 30 });
  }
  if (document.getElementById("outCards").checked) {
    outputs.push({ output_id: "cards", kind: "carousel", width_px: 1080, height_px: 1440, page_count: 5 });
  }
  if (document.getElementById("outArticle").checked) {
    outputs.push({ output_id: "article", kind: "article" });
  }
  const locked = document.getElementById("briefLocked").value.split(",").map(s => s.trim()).filter(Boolean);
  const script = document.getElementById("briefScript").value.trim() || null;
  const selectedProfile = document.getElementById("profileSelect")?.value || null;
  const payload = {
    schema_version: 1,
    ...(selectedProfile ? { profile_name: selectedProfile } : {}),
    brief: {
      goal: document.getElementById("briefGoal").value.trim(),
      audience: document.getElementById("briefAudience").value.trim(),
      locked_copy: locked,
      script,
      outline: script,
    },
    assets: state.assets.map(a => ({
      asset_id: a.asset_id,
      role: a.role_hint || (a.media_kind === "video" ? "video_source" : a.media_kind === "audio" ? "voiceover" : "product_photo"),
    })),
    outputs,
    approval: { plan: "auto", preview: "manual" },
  };
  const job = await api(`/v1/projects/${state.projectId}/jobs`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": `web_${Date.now()}` },
    body: JSON.stringify(payload),
  });
  state.jobId = job.job_id;
  await refreshJob();
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(refreshJob, 1500);
});

async function refreshJob() {
  if (!state.jobId) return;
  const job = await api(`/v1/jobs/${state.jobId}`);
  document.getElementById("jobSummary").innerHTML =
    `<b>${job.job_id}</b> · 状态: <span class="badge ${job.status}">${job.status}</span> · 方案版本 r${job.plan_revision} · 发布版本 v${job.release_revision}`;

  const actions = document.getElementById("jobActions");
  actions.innerHTML = "";
  if (job.status === "awaiting_approval") {
    const btn = document.createElement("button");
    btn.className = "primary";
    btn.textContent = `确认 ${job.current_stage || "preview"} (r${job.plan_revision}) 并生成成品`;
    btn.onclick = async () => {
      await api(`/v1/jobs/${job.job_id}/approvals`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stage: job.current_stage || "preview", plan_revision: job.plan_revision, decision: "approve", actor: "web_user" }),
      });
      await refreshJob();
    };
    actions.appendChild(btn);
  }
  if (["succeeded", "partial_success"].includes(job.status)) {
    const zipLink = document.createElement("a");
    zipLink.href = `/v1/jobs/${job.job_id}/manifest?format=zip`;
    zipLink.textContent = "下载成品 ZIP 包";
    actions.appendChild(zipLink);
  }

  const grid = document.getElementById("outputsGrid");
  grid.innerHTML = "";
  for (const [oid, out] of Object.entries(job.outputs || {})) {
    const card = document.createElement("div");
    card.className = "output-card";
    let mediaHtml = "";
    for (const art of out.artifacts || []) {
      if (art.mime_type === "video/mp4") {
        mediaHtml += `<video class="preview-media" controls src="${art.download_url}"></video>`;
      } else if (art.mime_type === "image/png" && (art.role === "cover" || art.role.startsWith("card_page_01"))) {
        mediaHtml += `<img class="preview-media" src="${art.download_url}" alt="${art.role}" />`;
      }
    }
    const links = (out.artifacts || []).map(a => `<a href="${a.download_url}" target="_blank">${a.role} (${a.stage})</a>`).join(" · ");
    card.innerHTML = `
      <div class="row"><b>${oid}</b> (${out.kind}) <span class="badge ${out.status}">${out.status}</span></div>
      ${mediaHtml}
      <div style="font-size:12px">${links || "暂无产物"}</div>
    `;
    grid.appendChild(card);
  }
}

refreshProjects().catch(console.error);
