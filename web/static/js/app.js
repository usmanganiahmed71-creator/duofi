// WiSolution Front-End Application Logic

document.addEventListener("DOMContentLoaded", () => {
  // Navigation Tabs
  const navButtons = document.querySelectorAll(".nav-btn");
  const tabPanels = document.querySelectorAll(".tab-panel");

  navButtons.forEach(btn => {
    btn.addEventListener("click", () => {
      navButtons.forEach(b => b.classList.remove("active"));
      tabPanels.forEach(p => p.classList.remove("active"));
      btn.classList.add("active");
      const targetId = `tab-${btn.getAttribute("data-tab")}`;
      const panel = document.getElementById(targetId);
      if (panel) panel.classList.add("active");
    });
  });

  // Strategy Mode Toggles
  const modeRadios = document.querySelectorAll("input[name='mode']");
  const weightSliderWrap = document.getElementById("weight-slider-wrap");
  const ratioSlider = document.getElementById("ratio-slider");
  const weightValA = document.getElementById("weight-val-a");
  const weightValB = document.getElementById("weight-val-b");

  modeRadios.forEach(r => {
    r.addEventListener("change", (e) => {
      if (e.target.value === "weighted") {
        weightSliderWrap.style.display = "flex";
      } else {
        weightSliderWrap.style.display = "none";
      }
      saveConfig();
    });
  });

  ratioSlider.addEventListener("input", (e) => {
    const valA = parseInt(e.target.value);
    const valB = 100 - valA;
    weightValA.textContent = `${valA}%`;
    weightValB.textContent = `${valB}%`;
  });

  ratioSlider.addEventListener("change", () => {
    saveConfig();
  });

  document.getElementById("domain-affinity-check").addEventListener("change", () => {
    saveConfig();
  });

  // System Proxy Switch
  const systemProxySwitch = document.getElementById("system-proxy-switch");
  systemProxySwitch.addEventListener("change", async (e) => {
    try {
      const res = await fetch("/api/proxy/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enable: e.target.checked })
      });
      const data = await res.json();
      systemProxySwitch.checked = data.enabled;
    } catch (err) {
      console.error("Proxy toggle error:", err);
    }
  });

  // Windows Routing Tune Button
  const btnOptimizeWin = document.getElementById("btn-optimize-win");
  btnOptimizeWin.addEventListener("click", async () => {
    btnOptimizeWin.disabled = true;
    btnOptimizeWin.textContent = "Tuning...";
    try {
      const res = await fetch("/api/optimize_routes", { method: "POST" });
      const data = await res.json();
      const failed = (data.results || []).filter(r => !r.success);
      if (failed.length === 0) {
        alert("Windows WeakHost multi-homing routing applied successfully!");
      } else {
        alert("Some routing settings require running WiSolution as Administrator.\n" + failed.map(f => `${f.interface}: needs admin rights`).join("\n"));
      }
    } catch (err) {
      alert("Note: Windows routing tune requires elevated permissions or was skipped.");
    } finally {
      btnOptimizeWin.disabled = false;
      btnOptimizeWin.textContent = "Tune Windows Routing";
    }
  });

  // 1-Click Speed Boost Optimizer
  const btnSpeedBoost = document.getElementById("btn-speed-boost");
  const badgeAutotune = document.getElementById("badge-autotune");
  const badgeAutotuneVal = document.getElementById("badge-autotune-val");
  const badgeBuffersVal = document.getElementById("badge-buffers-val");
  const boostFeedback = document.getElementById("boost-feedback");

  function renderAutotuneStatus(level, optimal, proxyTuning) {
    if (proxyTuning && proxyTuning.buffer_size_kb && badgeBuffersVal) {
      badgeBuffersVal.textContent = `${proxyTuning.buffer_size_kb} KB`;
    }
    if (badgeAutotune && badgeAutotuneVal) {
      badgeAutotuneVal.textContent = level || "unknown";
      badgeAutotune.classList.remove("active", "warn");
      badgeAutotune.classList.add(optimal ? "active" : "warn");
    }
  }

  async function loadSpeedBoostStatus() {
    try {
      const res = await fetch("/api/speed_boost/status");
      const data = await res.json();
      renderAutotuneStatus(data.tcp_autotuning, data.tcp_autotuning_optimal, data.proxy_tuning);
    } catch (err) {
      console.error("Speed boost status error:", err);
    }
  }

  if (btnSpeedBoost) {
    btnSpeedBoost.addEventListener("click", async () => {
      btnSpeedBoost.disabled = true;
      btnSpeedBoost.textContent = "Optimizing...";
      try {
        const res = await fetch("/api/speed_boost", { method: "POST" });
        const data = await res.json();
        renderAutotuneStatus(data.tcp_autotuning, data.tcp_autotuning_optimal, data.proxy_tuning);

        if (boostFeedback) {
          boostFeedback.style.display = "block";
          boostFeedback.classList.remove("ok", "warn");
          const lines = (data.actions || []).map(a =>
            `${a.success ? "✓" : "⚠"} ${a.name}: ${a.success ? "Enabled" : (a.requires_admin ? "Run app as Administrator to apply" : a.message)}`
          );
          if (data.status === "success") {
            boostFeedback.classList.add("ok");
            boostFeedback.textContent = "All optimizations active! " + lines.join(" • ");
          } else {
            boostFeedback.classList.add("warn");
            boostFeedback.textContent = lines.join(" • ");
          }
        }
      } catch (err) {
        if (boostFeedback) {
          boostFeedback.style.display = "block";
          boostFeedback.classList.add("warn");
          boostFeedback.textContent = "Could not apply Windows optimizations: " + err;
        }
      } finally {
        btnSpeedBoost.disabled = false;
        btnSpeedBoost.textContent = "1-Click Boost Speed";
      }
    });
  }

  // Copy buttons for browser parallel downloading flags
  document.querySelectorAll(".btn-copy").forEach(btn => {
    btn.addEventListener("click", async () => {
      const text = btn.getAttribute("data-copy");
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = "Copied!";
        setTimeout(() => { btn.textContent = "Copy"; }, 1400);
      } catch (err) {
        // Fallback selection copy
        const temp = document.createElement("textarea");
        temp.value = text;
        document.body.appendChild(temp);
        temp.select();
        document.execCommand("copy");
        document.body.removeChild(temp);
        btn.textContent = "Copied!";
        setTimeout(() => { btn.textContent = "Copy"; }, 1400);
      }
    });
  });

  // All-Browser System Proxy Script Controls
  const btnBrowsersEnable = document.getElementById("btn-browsers-enable");
  const btnBrowsersDisable = document.getElementById("btn-browsers-disable");
  const browsersFeedback = document.getElementById("browsers-feedback");

  function renderBrowserProxyStatus(state) {
    if (!state) return;

    const spPill = document.getElementById("badge-br-sysproxy");
    const spVal = document.getElementById("badge-br-sysproxy-val");
    if (spPill && spVal && state.system_proxy) {
      spPill.classList.remove("active", "warn");
      if (state.system_proxy.matches_wisolution) {
        spVal.textContent = `Active (${state.proxy_address})`;
        spPill.classList.add("active");
      } else if (state.system_proxy.enabled) {
        spVal.textContent = `Other (${state.system_proxy.server || "custom"})`;
        spPill.classList.add("warn");
      } else {
        spVal.textContent = "Disabled";
      }
      if (typeof systemProxySwitch !== "undefined" && systemProxySwitch) {
        systemProxySwitch.checked = Boolean(state.system_proxy.enabled);
      }
    }

    const envPill = document.getElementById("badge-br-env");
    const envVal = document.getElementById("badge-br-env-val");
    if (envPill && envVal && state.env_vars) {
      envPill.classList.remove("active", "warn");
      if (state.env_vars.configured) {
        envVal.textContent = "Configured";
        envPill.classList.add("active");
      } else {
        envVal.textContent = "Not Set";
      }
    }

    const ffPill = document.getElementById("badge-br-firefox");
    const ffVal = document.getElementById("badge-br-firefox-val");
    if (ffPill && ffVal && state.firefox) {
      ffPill.classList.remove("active", "warn");
      if (state.firefox.profiles_found === 0) {
        ffVal.textContent = "No Profiles";
      } else if (state.firefox.configured) {
        ffVal.textContent = `${state.firefox.configured_profiles.length}/${state.firefox.profiles_found} Configured`;
        ffPill.classList.add("active");
      } else {
        ffVal.textContent = `${state.firefox.profiles_found} Found (Not Set)`;
      }
    }
  }

  async function loadBrowserProxyStatus() {
    try {
      const res = await fetch("/api/browsers/status");
      const data = await res.json();
      renderBrowserProxyStatus(data);
    } catch (err) {
      console.error("Browser proxy status error:", err);
    }
  }

  async function runBrowserProxyAction(action) {
    if (btnBrowsersEnable) btnBrowsersEnable.disabled = true;
    if (btnBrowsersDisable) btnBrowsersDisable.disabled = true;
    try {
      const res = await fetch("/api/browsers/configure", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action })
      });
      const data = await res.json();
      if (data.state) renderBrowserProxyStatus(data.state);

      if (browsersFeedback) {
        browsersFeedback.style.display = "block";
        browsersFeedback.classList.remove("ok", "warn");
        const summary = (data.actions || []).map(a =>
          `${a.success ? "✓" : "⚠"} ${a.step}: ${a.message}`
        ).join(" • ");
        browsersFeedback.classList.add(data.status === "success" ? "ok" : "warn");
        browsersFeedback.textContent = summary || (data.message || "Done");
      }
    } catch (err) {
      if (browsersFeedback) {
        browsersFeedback.style.display = "block";
        browsersFeedback.classList.remove("ok");
        browsersFeedback.classList.add("warn");
        browsersFeedback.textContent = "Failed to configure system browser proxy: " + err;
      }
    } finally {
      if (btnBrowsersEnable) btnBrowsersEnable.disabled = false;
      if (btnBrowsersDisable) btnBrowsersDisable.disabled = false;
    }
  }

  if (btnBrowsersEnable) {
    btnBrowsersEnable.addEventListener("click", () => runBrowserProxyAction("enable"));
  }
  if (btnBrowsersDisable) {
    btnBrowsersDisable.addEventListener("click", () => runBrowserProxyAction("disable"));
  }

  // Select Interface Dropdowns
  const selectA = document.getElementById("select-iface-a");
  const selectB = document.getElementById("select-iface-b");
  const btnSaveConfig = document.getElementById("btn-save-config");

  btnSaveConfig.addEventListener("click", () => {
    saveConfig(true);
  });

  selectA.addEventListener("change", () => saveConfig());
  selectB.addEventListener("change", () => saveConfig());

  async function loadInterfaces() {
    try {
      const res = await fetch("/api/interfaces");
      const data = await res.json();
      
      // Handle Cloudflare WARP notice
      const warpBanner = document.getElementById("warp-alert-banner");
      if (warpBanner) {
        if (data.warp_status && data.warp_status.connected) {
          warpBanner.style.display = "flex";
        } else {
          warpBanner.style.display = "none";
        }
      }

      selectA.innerHTML = '<option value="">-- None --</option>';
      selectB.innerHTML = '<option value="">-- None --</option>';

      data.interfaces.forEach(iface => {
        const icon = iface.is_online ? "🟢" : "⚪";
        const statusTxt = iface.reachability_status || (iface.is_up ? "Connected" : "Disconnected");
        const label = `${icon} ${iface.name} - ${iface.description} (${iface.ip}) [${statusTxt}]`;
        
        const optA = document.createElement("option");
        optA.value = iface.name;
        optA.textContent = label;
        if (data.configured_a && data.configured_a.name === iface.name) {
          optA.selected = true;
        } else if (!data.configured_a && iface.is_online) {
          optA.selected = true;
        }
        selectA.appendChild(optA);

        const optB = document.createElement("option");
        optB.value = iface.name;
        optB.textContent = label;
        if (data.configured_b && data.configured_b.name === iface.name) {
          optB.selected = true;
        } else if (!data.configured_b && iface.name !== selectA.value) {
          optB.selected = true;
        }
        selectB.appendChild(optB);
      });

      // If initial config not applied, trigger save once
      if (!data.configured_a || !data.configured_b) {
        saveConfig();
      }

    } catch (err) {
      console.error("Load interfaces error:", err);
    }
  }

  async function saveConfig(showFeedback = false) {
    const ifaceA = selectA.value;
    const ifaceB = selectB.value;
    const selectedMode = document.querySelector("input[name='mode']:checked").value;
    const valA = parseInt(ratioSlider.value);
    const valB = 100 - valA;
    const domainAffinity = document.getElementById("domain-affinity-check").checked;

    try {
      const res = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          iface_a: ifaceA,
          iface_b: ifaceB,
          mode: selectedMode,
          weight_a: valA,
          weight_b: valB,
          domain_affinity: domainAffinity
        })
      });
      const data = await res.json();
      if (showFeedback) {
        btnSaveConfig.textContent = "✓ Applied!";
        setTimeout(() => { btnSaveConfig.textContent = "Apply Bonding"; }, 1500);
      }
    } catch (err) {
      console.error("Config save error:", err);
    }
  }

  // Real-time Canvas Chart
  const canvas = document.getElementById("bandwidthChart");
  const ctx = canvas.getContext("2d");
  const maxHistory = 40;
  const historyData = {
    rxA: new Array(maxHistory).fill(0),
    rxB: new Array(maxHistory).fill(0),
    rxTotal: new Array(maxHistory).fill(0)
  };

  function renderChart() {
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    // Compute max value for scaling
    let maxVal = 5.0; // minimum scale 5 Mbps
    for (let i = 0; i < maxHistory; i++) {
      if (historyData.rxTotal[i] > maxVal) maxVal = historyData.rxTotal[i];
    }
    maxVal = Math.ceil(maxVal * 1.25);

    // Draw grid lines
    ctx.strokeStyle = "rgba(255, 255, 255, 0.05)";
    ctx.lineWidth = 1;
    for (let y = 0; y <= 4; y++) {
      const yPos = (h - 20) * (y / 4) + 10;
      ctx.beginPath();
      ctx.moveTo(40, yPos);
      ctx.lineTo(w - 10, yPos);
      ctx.stroke();

      // Label
      ctx.fillStyle = "rgba(255, 255, 255, 0.3)";
      ctx.font = "10px JetBrains Mono";
      const lblVal = (maxVal * (1 - y / 4)).toFixed(1);
      ctx.fillText(`${lblVal}M`, 5, yPos + 3);
    }

    const stepX = (w - 50) / (maxHistory - 1);

    function drawLine(dataArr, color, fillColor) {
      ctx.beginPath();
      for (let i = 0; i < maxHistory; i++) {
        const x = 40 + i * stepX;
        const y = (h - 20) - (dataArr[i] / maxVal) * (h - 30);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }

      ctx.strokeStyle = color;
      ctx.lineWidth = 2.5;
      ctx.stroke();

      if (fillColor) {
        ctx.lineTo(40 + (maxHistory - 1) * stepX, h - 20);
        ctx.lineTo(40, h - 20);
        ctx.closePath();
        ctx.fillStyle = fillColor;
        ctx.fill();
      }
    }

    // Draw total (area)
    drawLine(historyData.rxTotal, "#10b981", "rgba(16, 185, 129, 0.08)");
    // Draw Link A (line)
    drawLine(historyData.rxA, "#38bdf8", null);
    // Draw Link B (line)
    drawLine(historyData.rxB, "#a855f7", null);
  }

  // Format Bytes helper
  function formatBytes(bytes) {
    if (bytes === 0) return "0 MB";
    const k = 1024;
    const sizes = ["B", "KB", "MB", "GB", "TB"];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + " " + sizes[i];
  }

  // Telemetry Polling Loop
  async function pollTelemetry() {
    try {
      const res = await fetch("/api/telemetry");
      const data = await res.json();

      // Top status
      systemProxySwitch.checked = data.system_proxy_enabled;
      document.getElementById("footer-port").textContent = data.proxy_port;

      // Link A
      const descA = document.getElementById("iface-a-desc");
      if (descA) descA.textContent = data.interface_a.description || data.interface_a.name;
      const statA = document.getElementById("iface-a-status");
      if (statA) {
        statA.textContent = data.interface_a.status || (data.interface_a.is_online ? "Online" : "Offline");
        statA.style.color = data.interface_a.is_online ? "#10b981" : (data.interface_a.status.includes("VPN") ? "#f59e0b" : "#94a3b8");
      }
      document.getElementById("iface-a-type").textContent = data.interface_a.type || "Link 1";
      document.getElementById("iface-a-ip").textContent = data.interface_a.ip;
      document.getElementById("iface-a-gw").textContent = data.interface_a.gateway;
      document.getElementById("iface-a-conns").textContent = data.interface_a.active_conns;
      document.getElementById("iface-a-rx").textContent = data.interface_a.rx_mbps.toFixed(2);
      document.getElementById("iface-a-tx").textContent = data.interface_a.tx_mbps.toFixed(2);
      document.getElementById("iface-a-total").textContent = formatBytes(data.interface_a.transferred_rx + data.interface_a.transferred_tx);

      // Link B
      const descB = document.getElementById("iface-b-desc");
      if (descB) descB.textContent = data.interface_b.description || data.interface_b.name;
      const statB = document.getElementById("iface-b-status");
      if (statB) {
        statB.textContent = data.interface_b.status || (data.interface_b.is_online ? "Online" : "Offline");
        statB.style.color = data.interface_b.is_online ? "#10b981" : (data.interface_b.status.includes("VPN") ? "#f59e0b" : "#94a3b8");
      }
      document.getElementById("iface-b-type").textContent = data.interface_b.type || "Link 2";
      document.getElementById("iface-b-ip").textContent = data.interface_b.ip;
      document.getElementById("iface-b-gw").textContent = data.interface_b.gateway;
      document.getElementById("iface-b-conns").textContent = data.interface_b.active_conns;
      document.getElementById("iface-b-rx").textContent = data.interface_b.rx_mbps.toFixed(2);
      document.getElementById("iface-b-tx").textContent = data.interface_b.tx_mbps.toFixed(2);
      document.getElementById("iface-b-total").textContent = formatBytes(data.interface_b.transferred_rx + data.interface_b.transferred_tx);

      // Combined
      document.getElementById("combined-rx").textContent = data.combined.rx_mbps.toFixed(2);
      document.getElementById("combined-tx").textContent = data.combined.tx_mbps.toFixed(2);
      document.getElementById("combined-streams").textContent = data.combined.total_active_conns;

      // Shift & push to chart
      historyData.rxA.shift();
      historyData.rxA.push(data.interface_a.rx_mbps);

      historyData.rxB.shift();
      historyData.rxB.push(data.interface_b.rx_mbps);

      historyData.rxTotal.shift();
      historyData.rxTotal.push(data.combined.rx_mbps);

      renderChart();

    } catch (err) {
      console.error("Telemetry error:", err);
    }
  }

  // Turbo Downloader logic
  const btnStartTurbo = document.getElementById("btn-start-turbo");
  const btnCancelTurbo = document.getElementById("btn-cancel-turbo");
  const turboProgressBox = document.getElementById("turbo-progress-box");
  const chunksContainer = document.getElementById("chunks-container");
  let turboPollTimer = null;

  btnStartTurbo.addEventListener("click", async () => {
    const url = document.getElementById("turbo-url").value.trim();
    const chunks = document.getElementById("turbo-chunks").value;
    const saveDir = document.getElementById("turbo-save").value.trim();

    if (!url) return alert("Please enter a valid URL.");

    btnStartTurbo.style.display = "none";
    btnCancelTurbo.style.display = "inline-flex";
    turboProgressBox.style.display = "flex";

    try {
      const res = await fetch("/api/turbo/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, chunks, save_dir: saveDir })
      });
      const data = await res.json();
      if (data.status !== "success") {
        alert(data.message);
        btnStartTurbo.style.display = "inline-flex";
        btnCancelTurbo.style.display = "none";
        return;
      }

      if (turboPollTimer) clearInterval(turboPollTimer);
      turboPollTimer = setInterval(pollTurboStatus, 600);

    } catch (err) {
      console.error("Turbo start error:", err);
    }
  });

  btnCancelTurbo.addEventListener("click", async () => {
    await fetch("/api/turbo/cancel", { method: "POST" });
    btnStartTurbo.style.display = "inline-flex";
    btnCancelTurbo.style.display = "none";
  });

  async function pollTurboStatus() {
    try {
      const res = await fetch("/api/turbo/status");
      const data = await res.json();

      document.getElementById("turbo-speed").textContent = `${data.speed_mbps.toFixed(2)} Mbps`;
      document.getElementById("turbo-percent").textContent = `${data.progress_percent}%`;
      document.getElementById("turbo-bar").style.width = `${data.progress_percent}%`;
      document.getElementById("turbo-downloaded").textContent = `${formatBytes(data.downloaded_bytes)} / ${formatBytes(data.file_size)}`;
      document.getElementById("turbo-bytes-a").textContent = formatBytes(data.bytes_iface_a);
      document.getElementById("turbo-bytes-b").textContent = formatBytes(data.bytes_iface_b);

      // Render chunk blocks
      if (data.chunks && data.chunks.length > 0) {
        chunksContainer.innerHTML = "";
        data.chunks.forEach(c => {
          const block = document.createElement("div");
          block.className = `chunk-block ${c.iface_id === 'a' ? 'iface-a-chunk' : 'iface-b-chunk'} ${c.status === 'completed' ? 'chunk-completed' : ''}`;
          
          const pct = c.total_bytes > 0 ? Math.round((c.downloaded / c.total_bytes) * 100) : 0;
          block.innerHTML = `
            <div class="chunk-id">
              <span>Part #${c.id + 1} (${c.iface_id === 'a' ? 'Link 1' : 'Link 2'})</span>
              <span>${pct}%</span>
            </div>
            <div class="chunk-status-txt">${formatBytes(c.downloaded)} • ${c.status}</div>
          `;
          chunksContainer.appendChild(block);
        });
      }

      if (data.status === "completed" || data.status === "failed" || data.status === "cancelled") {
        clearInterval(turboPollTimer);
        btnStartTurbo.style.display = "inline-flex";
        btnCancelTurbo.style.display = "none";
        if (data.status === "completed") {
          alert(`Download complete! Saved to:\n${data.save_path}`);
        } else if (data.status === "failed") {
          alert(`Download failed: ${data.error_message}`);
        }
      }

    } catch (err) {
      console.error("Turbo poll error:", err);
    }
  }

  // Benchmark Tab logic
  const btnStartBench = document.getElementById("btn-start-bench");
  const benchStreamsSelect = document.getElementById("bench-streams");
  const benchPhaseLabel = document.getElementById("bench-phase-label");
  let benchPollTimer = null;

  btnStartBench.addEventListener("click", async () => {
    btnStartBench.disabled = true;
    const badge = document.getElementById("bench-boost-badge");
    if (badge) badge.style.display = "none";
    const modeNote = document.getElementById("bench-mode-note");
    if (modeNote) modeNote.textContent = "";
    const streams = benchStreamsSelect ? parseInt(benchStreamsSelect.value, 10) : 4;
    try {
      const res = await fetch("/api/speedtest/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ streams_per_link: streams })
      });
      const data = await res.json();
      if (data.status !== "success") {
        alert(data.message);
        btnStartBench.disabled = false;
        return;
      }

      if (benchPollTimer) clearInterval(benchPollTimer);
      benchPollTimer = setInterval(pollBenchStatus, 500);

    } catch (err) {
      console.error("Bench start error:", err);
      btnStartBench.disabled = false;
    }
  });

  async function pollBenchStatus() {
    try {
      const res = await fetch("/api/speedtest/status");
      const data = await res.json();

      benchPhaseLabel.textContent = data.current_phase || "Testing...";
      
      const noteA = document.getElementById("bench-note-a");
      if (noteA) noteA.textContent = data.note_a ? `Status: ${data.note_a}` : "";
      const noteB = document.getElementById("bench-note-b");
      if (noteB) noteB.textContent = data.note_b ? `Status: ${data.note_b}` : "";
      const modeNote = document.getElementById("bench-mode-note");
      if (modeNote && data.mode_note) modeNote.textContent = data.mode_note;

      const valA = data.speed_a_mbps || 0;
      const valB = data.speed_b_mbps || 0;
      const valC = data.speed_combined_mbps || 0;
      const scaleMax = Math.max(10, valA, valB, valC);

      if (valA > 0) {
        document.getElementById("bench-speed-a").textContent = valA.toFixed(1);
        document.getElementById("bench-bar-a").style.width = `${Math.min(100, (valA / scaleMax) * 100)}%`;
      } else if (data.status === "completed") {
        document.getElementById("bench-speed-a").textContent = "0.0";
        document.getElementById("bench-bar-a").style.width = "0%";
      }

      if (valB > 0) {
        document.getElementById("bench-speed-b").textContent = valB.toFixed(1);
        document.getElementById("bench-bar-b").style.width = `${Math.min(100, (valB / scaleMax) * 100)}%`;
      } else if (data.status === "completed") {
        document.getElementById("bench-speed-b").textContent = "0.0";
        document.getElementById("bench-bar-b").style.width = "0%";
      }

      if (valC > 0) {
        document.getElementById("bench-speed-combined").textContent = valC.toFixed(1);
        document.getElementById("bench-bar-combined").style.width = `${Math.min(100, (valC / scaleMax) * 100)}%`;
      }

      if (data.status === "completed") {
        clearInterval(benchPollTimer);
        btnStartBench.disabled = false;
        benchPhaseLabel.textContent = "Benchmark complete!";
        
        const badge = document.getElementById("bench-boost-badge");
        const val = document.getElementById("bench-boost-val");
        if (data.boost_percentage > 0) {
          val.textContent = `+${data.boost_percentage}%`;
          badge.style.display = "block";
        } else {
          badge.style.display = "none";
        }
      } else if (data.status === "error") {
        clearInterval(benchPollTimer);
        btnStartBench.disabled = false;
        benchPhaseLabel.textContent = `Error: ${data.error}`;
      }

    } catch (err) {
      console.error("Bench poll error:", err);
    }
  }

  // Initialize
  loadInterfaces();
  loadSpeedBoostStatus();
  loadBrowserProxyStatus();
  setInterval(pollTelemetry, 1000);
});

