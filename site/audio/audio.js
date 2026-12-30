(function () {
  "use strict";

  var midi = window.F76AudioMidi;
  var dsp = window.F76AudioDsp;
  var zip = window.F76AudioZip;

  var STEMS = [
    { id: "houseDrums", label: "House Drums", defaultGain: 0.9 },
    { id: "trapDrums", label: "Trap Drums", defaultGain: 0.85 },
    { id: "bass808", label: "808 Bass", defaultGain: 0.9 },
    { id: "cloudPad", label: "Cloud Pad", defaultGain: 0.72 },
    { id: "rockGuitar", label: "Rock Guitar", defaultGain: 0.78 }
  ];

  var state = {
    arrangement: null,
    audioCtx: null,
    analyser: null,
    masterGain: null,
    isPlaying: false,
    loopEnabled: true,
    playStartCtxTime: 0,
    playTimer: null,
    rafId: null,
    activeVocalSrc: null,
    rawVocalBuffer: null,
    rawVocalName: "",
    tunedVocalBuffer: null,
    mediaRecorder: null,
    recChunks: [],
    isRecording: false,
    stemState: {}
  };

  STEMS.forEach(function (s) {
    state.stemState[s.id] = { gain: s.defaultGain, muted: false, solo: false };
  });

  function $(id) {
    return document.getElementById(id);
  }

  function ensureAudioCtx() {
    if (!state.audioCtx) {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      state.audioCtx = new Ctx();
      state.masterGain = state.audioCtx.createGain();
      state.masterGain.gain.value = 0.88;
      state.analyser = state.audioCtx.createAnalyser();
      state.analyser.fftSize = 256;
      state.masterGain.connect(state.analyser);
      state.analyser.connect(state.audioCtx.destination);
    }
    if (state.audioCtx.state === "suspended") {
      return state.audioCtx.resume();
    }
    return Promise.resolve();
  }

  function setStatus(id, text, tone) {
    var el = $(id);
    if (!el) return;
    el.textContent = text;
    el.className = "audio-status" + (tone ? " audio-status-" + tone : "");
  }

  function effectiveStemGains() {
    var anySolo = STEMS.some(function (s) { return state.stemState[s.id].solo; });
    var out = {};
    STEMS.forEach(function (s) {
      var st = state.stemState[s.id];
      var audible = anySolo ? st.solo : !st.muted;
      out[s.id] = audible ? st.gain : 0;
    });
    return out;
  }

  function readConfig() {
    return {
      keyIndex: Number($("selKey").value),
      scale: $("selScale").value,
      bpm: Number($("rngBpm").value),
      bars: Number($("selBars").value),
      seed: Number($("inpSeed").value) || 7601,
      blend: {
        house: Number($("rngHouse").value) / 100,
        trap: Number($("rngTrap").value) / 100,
        cloud: Number($("rngCloud").value) / 100,
        rock: Number($("rngRock").value) / 100
      }
    };
  }

  function updateValueLabels() {
    $("valBpm").textContent = $("rngBpm").value + " BPM";
    $("valHouse").textContent = $("rngHouse").value + "%";
    $("valTrap").textContent = $("rngTrap").value + "%";
    $("valCloud").textContent = $("rngCloud").value + "%";
    $("valRock").textContent = $("rngRock").value + "%";
    $("valRetune").textContent = $("rngRetune").value + "%";
    $("valTuneMix").textContent = $("rngTuneMix").value + "%";
    $("valReverb").textContent = $("rngReverb").value + "%";
    $("valDelay").textContent = $("rngDelay").value + "%";
    $("valSidechain").textContent = $("rngSidechain").value + "%";
    $("valOffset").textContent = $("rngOffset").value + " ms";
    $("valVocalGain").textContent = $("rngVocalGain").value + "%";
  }

  function regenerateArrangement(quiet) {
    state.arrangement = midi.generateArrangement(readConfig());
    var arr = state.arrangement;
    $("pillKey").textContent = arr.keyName + " " + arr.scaleLabel;
    $("pillBpm").textContent = arr.bpm + " BPM";
    $("pillChords").textContent = arr.progressionLabel;
    $("canvasMeta").textContent = arr.bars + " bars (" + arr.durationSec.toFixed(1) + " s) | seed " + arr.seed;
    drawCanvas(0);
    if (!quiet) {
      setStatus("beatStatus", "Generated " + arr.bars + "-bar arrangement in " + arr.keyName + " " + arr.scaleLabel + " (" + arr.progressionLabel + ").", "ok");
    }
  }

  function buildStemMixer() {
    var container = $("stemList");
    while (container.firstChild) container.removeChild(container.firstChild);
    STEMS.forEach(function (stem) {
      var row = document.createElement("div");
      row.className = "audio-stem";

      var label = document.createElement("span");
      label.className = "audio-stem-name";
      label.textContent = stem.label;

      var slider = document.createElement("input");
      slider.type = "range";
      slider.min = "0";
      slider.max = "120";
      slider.value = String(Math.round(stem.defaultGain * 100));
      slider.setAttribute("aria-label", stem.label + " volume");
      slider.addEventListener("input", function () {
        state.stemState[stem.id].gain = Number(slider.value) / 100;
      });

      var btnMute = document.createElement("button");
      btnMute.type = "button";
      btnMute.className = "audio-btn audio-btn-sm";
      btnMute.textContent = "M";
      btnMute.title = "Mute " + stem.label;
      btnMute.addEventListener("click", function () {
        var next = !state.stemState[stem.id].muted;
        state.stemState[stem.id].muted = next;
        btnMute.classList.toggle("audio-btn-active", next);
      });

      var btnSolo = document.createElement("button");
      btnSolo.type = "button";
      btnSolo.className = "audio-btn audio-btn-sm";
      btnSolo.textContent = "S";
      btnSolo.title = "Solo " + stem.label;
      btnSolo.addEventListener("click", function () {
        var next = !state.stemState[stem.id].solo;
        state.stemState[stem.id].solo = next;
        btnSolo.classList.toggle("audio-btn-active", next);
      });

      row.appendChild(label);
      row.appendChild(slider);
      row.appendChild(btnMute);
      row.appendChild(btnSolo);
      container.appendChild(row);
    });
  }

  function formatTime(sec) {
    var s = Math.max(0, Math.floor(sec));
    var m = Math.floor(s / 60);
    var rem = s % 60;
    return String(m).padStart(2, "0") + ":" + String(rem).padStart(2, "0");
  }

  function stopPlayback() {
    state.isPlaying = false;
    if (state.playTimer) {
      clearTimeout(state.playTimer);
      state.playTimer = null;
    }
    if (state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
    if (state.activeVocalSrc) {
      try { state.activeVocalSrc.stop(); } catch (_) {}
      state.activeVocalSrc = null;
    }
    if (state.audioCtx && state.masterGain) {
      try {
        state.masterGain.disconnect();
        state.masterGain = state.audioCtx.createGain();
        state.masterGain.gain.value = 0.88;
        state.masterGain.connect(state.analyser);
      } catch (_) {}
    }
    $("btnPlay").disabled = false;
    $("btnStop").disabled = true;
    $("playClock").textContent = "00:00 / " + formatTime(state.arrangement ? state.arrangement.durationSec : 0);
    drawCanvas(0);
  }

  function scheduleCycle() {
    if (!state.isPlaying || !state.audioCtx) return;
    var arr = state.arrangement;
    var startAt = state.audioCtx.currentTime + 0.05;
    state.playStartCtxTime = startAt;
    dsp.renderBeatSchedule(state.audioCtx, state.masterGain, arr, effectiveStemGains(), startAt);

    if (state.tunedVocalBuffer && $("chkIncludeVocal").checked) {
      var vSrc = state.audioCtx.createBufferSource();
      vSrc.buffer = state.tunedVocalBuffer;
      var vGain = state.audioCtx.createGain();
      vGain.gain.value = Number($("rngVocalGain").value) / 100;
      var offsetSec = Number($("rngOffset").value) / 1000;
      vSrc.connect(vGain);
      vGain.connect(state.masterGain);
      if (offsetSec >= 0) {
        vSrc.start(startAt + offsetSec);
      } else {
        vSrc.start(startAt, Math.min(state.tunedVocalBuffer.duration - 0.01, Math.abs(offsetSec)));
      }
      state.activeVocalSrc = vSrc;
    }

    var delayMs = Math.max(250, Math.round(arr.durationSec * 1000) + 40);
    state.playTimer = setTimeout(function () {
      if (!state.isPlaying) return;
      if (state.loopEnabled) {
        scheduleCycle();
      } else {
        stopPlayback();
      }
    }, delayMs);
  }

  function startPlayback() {
    regenerateArrangement(true);
    ensureAudioCtx().then(function () {
      stopPlayback();
      state.isPlaying = true;
      state.loopEnabled = $("chkLoop").checked;
      $("btnPlay").disabled = true;
      $("btnStop").disabled = false;
      scheduleCycle();
      function tick() {
        if (!state.isPlaying) return;
        var elapsed = Math.max(0, state.audioCtx.currentTime - state.playStartCtxTime);
        var clamped = Math.min(state.arrangement.durationSec, elapsed);
        var progress = state.arrangement.durationSec > 0 ? clamped / state.arrangement.durationSec : 0;
        $("playClock").textContent = formatTime(clamped) + " / " + formatTime(state.arrangement.durationSec);
        drawCanvas(progress);
        state.rafId = requestAnimationFrame(tick);
      }
      state.rafId = requestAnimationFrame(tick);
    }).catch(function (err) {
      setStatus("beatStatus", "Audio playback failed: " + err.message, "err");
    });
  }

  function drawCanvas(progress) {
    var canvas = $("studioCanvas");
    if (!canvas || !state.arrangement) return;
    var ctx = canvas.getContext("2d");
    var w = canvas.width;
    var h = canvas.height;
    var styles = getComputedStyle(document.documentElement);
    var colBg = styles.getPropertyValue("--bg-canvas").trim();
    var colRail = styles.getPropertyValue("--bg-rail").trim();
    var colLine = styles.getPropertyValue("--line").trim();
    var colGold = styles.getPropertyValue("--accent-gold").trim();
    var colCream = styles.getPropertyValue("--text-cream").trim();
    var colMuted = styles.getPropertyValue("--text-muted").trim();
    var colOk = styles.getPropertyValue("--status-ok").trim();
    var colWarn = styles.getPropertyValue("--status-warn").trim();
    var colRisk = styles.getPropertyValue("--status-risk").trim();
    var colSurfAlt = styles.getPropertyValue("--bg-surface-alt").trim();

    ctx.fillStyle = colBg;
    ctx.fillRect(0, 0, w, h);

    var arr = state.arrangement;
    var headerH = 28;
    var lanesTop = headerH + 6;
    var laneCount = 5;
    var spectrumH = 54;
    var lanesH = h - lanesTop - spectrumH - 12;
    var laneH = lanesH / laneCount;
    var leftPad = 88;
    var trackW = w - leftPad - 12;

    // Section header bars
    for (var s = 0; s < arr.sections.length; s++) {
      var sec = arr.sections[s];
      var sx = leftPad + (sec.startBar / arr.bars) * trackW;
      var sw = (sec.bars / arr.bars) * trackW;
      ctx.fillStyle = s % 2 === 0 ? colRail : colSurfAlt;
      ctx.fillRect(sx, 4, sw - 2, headerH - 4);
      ctx.strokeStyle = colLine;
      ctx.strokeRect(sx, 4, sw - 2, headerH - 4);
      ctx.fillStyle = sec.name.indexOf("Drop") === 0 ? colGold : colCream;
      ctx.font = "bold 11px monospace";
      ctx.fillText(sec.name, sx + 6, 20);
    }

    var laneMeta = [
      { id: "houseDrums", name: "House", color: colGold },
      { id: "trapDrums", name: "Trap", color: colOk },
      { id: "bass808", name: "808", color: colWarn },
      { id: "cloudPad", name: "Cloud", color: colCream },
      { id: "rockGuitar", name: "Rock", color: colRisk }
    ];

    for (var l = 0; l < laneMeta.length; l++) {
      var lm = laneMeta[l];
      var y = lanesTop + l * laneH;
      ctx.fillStyle = colMuted;
      ctx.font = "11px monospace";
      ctx.fillText(lm.name, 10, y + laneH * 0.62);

      ctx.strokeStyle = colLine;
      ctx.beginPath();
      ctx.moveTo(leftPad, y + laneH);
      ctx.lineTo(leftPad + trackW, y + laneH);
      ctx.stroke();

      var events = arr.tracks[lm.id];
      ctx.fillStyle = lm.color;
      for (var i = 0; i < events.length; i++) {
        var ev = events[i];
        var ex = leftPad + (ev.beat / arr.totalBeats) * trackW;
        var ew = Math.max(2, (ev.dur / arr.totalBeats) * trackW);
        var eh = Math.max(3, laneH * 0.56);
        var ey = y + (laneH - eh) * 0.5;
        ctx.globalAlpha = Math.max(0.28, (ev.vel || 90) / 127);
        ctx.fillRect(ex, ey, ew, eh);
      }
      ctx.globalAlpha = 1.0;
    }

    // Spectrum bar strip at bottom
    var specY = h - spectrumH - 4;
    ctx.fillStyle = colRail;
    ctx.fillRect(leftPad, specY, trackW, spectrumH);
    ctx.strokeStyle = colLine;
    ctx.strokeRect(leftPad, specY, trackW, spectrumH);
    ctx.fillStyle = colMuted;
    ctx.font = "10px monospace";
    ctx.fillText("Spectrum", 10, specY + spectrumH * 0.58);

    if (state.analyser && state.isPlaying) {
      var bins = new Uint8Array(state.analyser.frequencyBinCount);
      state.analyser.getByteFrequencyData(bins);
      var barW = trackW / bins.length;
      ctx.fillStyle = colGold;
      for (var b = 0; b < bins.length; b++) {
        var bh = (bins[b] / 255) * (spectrumH - 6);
        ctx.fillRect(leftPad + b * barW, specY + spectrumH - bh - 2, Math.max(1, barW - 1), bh);
      }
    }

    // Playhead
    if (progress > 0) {
      var px = leftPad + progress * trackW;
      ctx.strokeStyle = colGold;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(px, 4);
      ctx.lineTo(px, h - 4);
      ctx.stroke();
      ctx.lineWidth = 1;
    }
  }

  function processVocal() {
    if (!state.rawVocalBuffer) {
      setStatus("vocalStatus", "Upload a vocal file, record a mic take, or load the demo vocal first.", "warn");
      return;
    }
    $("btnProcessVocal").disabled = true;
    setStatus("vocalStatus", "Detecting pitch (YIN) and locking to " + state.arrangement.keyName + " " + state.arrangement.scaleLabel + "...", "");
    ensureAudioCtx().then(function () {
      var result = dsp.tuneVocalBuffer(state.audioCtx, state.rawVocalBuffer, {
        keyIndex: state.arrangement.keyIndex,
        scale: state.arrangement.scale,
        retuneSpeed: Number($("rngRetune").value) / 100,
        tuneMix: Number($("rngTuneMix").value) / 100
      });
      $("statFrames").textContent = String(result.stats.voicedFrames);
      $("statCents").textContent = result.stats.avgCorrectionCents + " cents";
      $("statRange").textContent = result.stats.minNote + " - " + result.stats.maxNote;
      $("statSource").textContent = state.rawVocalName || "Loaded vocal";

      return dsp.applyVocalFxOffline(result.buffer, state.arrangement, {
        reverb: Number($("rngReverb").value) / 100,
        delay: Number($("rngDelay").value) / 100,
        sidechain: Number($("rngSidechain").value) / 100
      });
    }).then(function (fxBuffer) {
      state.tunedVocalBuffer = fxBuffer;
      $("btnExportVocal").disabled = false;
      $("chkIncludeVocal").checked = true;
      setStatus("vocalStatus", "Vocal tuned & processed (" + fxBuffer.duration.toFixed(1) + " s). Ready for playback and export.", "ok");
    }).catch(function (err) {
      setStatus("vocalStatus", "Vocal processing failed: " + err.message, "err");
    }).finally(function () {
      $("btnProcessVocal").disabled = false;
    });
  }

  function handleVocalUpload(ev) {
    var file = ev.target.files && ev.target.files[0];
    if (!file) return;
    setStatus("vocalStatus", "Decoding " + file.name + "...", "");
    ensureAudioCtx().then(function () {
      return file.arrayBuffer();
    }).then(function (buf) {
      return state.audioCtx.decodeAudioData(buf);
    }).then(function (decoded) {
      state.rawVocalBuffer = decoded;
      state.rawVocalName = file.name;
      $("statSource").textContent = file.name;
      setStatus("vocalStatus", "Loaded " + file.name + " (" + decoded.duration.toFixed(1) + " s). Click Process & Tune Vocal.", "ok");
    }).catch(function (err) {
      setStatus("vocalStatus", "Could not decode audio file: " + err.message, "err");
    });
  }

  function toggleRecord() {
    if (state.isRecording) {
      if (state.mediaRecorder) state.mediaRecorder.stop();
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setStatus("vocalStatus", "Microphone capture is unavailable in this browser context.", "err");
      return;
    }
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      state.recChunks = [];
      var mr = new MediaRecorder(stream);
      state.mediaRecorder = mr;
      state.isRecording = true;
      $("btnRecord").textContent = "Stop Recording";
      $("btnRecord").classList.add("audio-btn-warn");
      setStatus("vocalStatus", "Recording microphone take... click Stop Recording when done.", "warn");

      mr.ondataavailable = function (e) {
        if (e.data && e.data.size > 0) state.recChunks.push(e.data);
      };
      mr.onstop = function () {
        stream.getTracks().forEach(function (t) { t.stop(); });
        state.isRecording = false;
        $("btnRecord").textContent = "Record Mic";
        $("btnRecord").classList.remove("audio-btn-warn");
        var blob = new Blob(state.recChunks, { type: mr.mimeType || "audio/webm" });
        ensureAudioCtx().then(function () {
          return blob.arrayBuffer();
        }).then(function (ab) {
          return state.audioCtx.decodeAudioData(ab);
        }).then(function (decoded) {
          state.rawVocalBuffer = decoded;
          state.rawVocalName = "Mic take";
          $("statSource").textContent = "Mic take";
          setStatus("vocalStatus", "Recorded " + decoded.duration.toFixed(1) + " s take. Click Process & Tune Vocal.", "ok");
        }).catch(function (err) {
          setStatus("vocalStatus", "Could not decode mic recording: " + err.message, "err");
        });
      };
      mr.start();
    }).catch(function (err) {
      setStatus("vocalStatus", "Microphone access denied: " + err.message, "err");
    });
  }

  function loadDemoVocal() {
    ensureAudioCtx().then(function () {
      state.rawVocalBuffer = dsp.generateDemoVocal(state.audioCtx, state.arrangement);
      state.rawVocalName = "Demo vocal (±35c)";
      $("statSource").textContent = state.rawVocalName;
      setStatus("vocalStatus", "Loaded synthetic demo vocal intentionally detuned ±35 cents. Processing now...", "");
      processVocal();
    }).catch(function (err) {
      setStatus("vocalStatus", "Demo vocal error: " + err.message, "err");
    });
  }

  function triggerDownload(bytes, filename, mime) {
    var blob = new Blob([bytes], { type: mime });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }

  function exportBaseName() {
    var arr = state.arrangement;
    var keySlug = arr.keyName.toLowerCase().replace("#", "s");
    return "f76_" + keySlug + "_" + arr.scale + "_" + arr.bpm + "bpm_" + arr.seed;
  }

  function exportMidi() {
    var bytes = midi.buildMidiFile(state.arrangement);
    triggerDownload(bytes, exportBaseName() + ".mid", "audio/midi");
    setStatus("exportStatus", "Exported multi-track MIDI (" + bytes.length + " bytes).", "ok");
  }

  function exportReaper() {
    var hasVocal = Boolean(state.tunedVocalBuffer && $("chkIncludeVocal").checked);
    var rpp = midi.buildReaperProject(state.arrangement, hasVocal);
    triggerDownload(new TextEncoder().encode(rpp), exportBaseName() + ".rpp", "text/plain");
    setStatus("exportStatus", "Exported REAPER project file (.rpp).", "ok");
  }

  function exportVocalWav() {
    if (!state.tunedVocalBuffer) return;
    var wavBytes = zip.encodeWav(state.tunedVocalBuffer);
    triggerDownload(wavBytes, exportBaseName() + "_vocal_tuned.wav", "audio/wav");
    setStatus("exportStatus", "Exported tuned vocal WAV (" + Math.round(wavBytes.length / 1024) + " KB).", "ok");
  }

  function exportMasterWav() {
    setStatus("exportStatus", "Rendering master stereo WAV offline...", "");
    var vocal = $("chkIncludeVocal").checked ? state.tunedVocalBuffer : null;
    dsp.renderMasterOffline(state.arrangement, effectiveStemGains(), vocal, {
      gain: Number($("rngVocalGain").value) / 100,
      offsetMs: Number($("rngOffset").value)
    }).then(function (buf) {
      var wavBytes = zip.encodeWav(buf);
      triggerDownload(wavBytes, exportBaseName() + "_master.wav", "audio/wav");
      setStatus("exportStatus", "Exported master WAV (" + (wavBytes.length / (1024 * 1024)).toFixed(2) + " MB).", "ok");
    }).catch(function (err) {
      setStatus("exportStatus", "Master WAV render failed: " + err.message, "err");
    });
  }

  function exportDawBundle() {
    var btn = $("btnExportZip");
    btn.disabled = true;
    setStatus("exportStatus", "Rendering stems and assembling DAW bundle (.zip)...", "");
    var hasVocal = Boolean(state.tunedVocalBuffer && $("chkIncludeVocal").checked);
    dsp.renderBeatOffline(state.arrangement, effectiveStemGains()).then(function (beatBuf) {
      var beatWav = zip.encodeWav(beatBuf);
      var midiBytes = midi.buildMidiFile(state.arrangement);
      var rppText = midi.buildReaperProject(state.arrangement, hasVocal);
      var flpPy = midi.buildFlpScript(state.arrangement);
      var logicPy = midi.buildLogicScript(state.arrangement);
      var readme = midi.buildReadme(state.arrangement, hasVocal);

      var entries = [
        { name: "README.txt", data: readme },
        { name: "beat.mid", data: midiBytes },
        { name: "project.rpp", data: rppText },
        { name: "stems/beat_mix.wav", data: beatWav },
        { name: "scripts/make_flp.py", data: flpPy },
        { name: "scripts/make_logicx.py", data: logicPy }
      ];
      if (hasVocal) {
        entries.push({ name: "stems/vocal_tuned.wav", data: zip.encodeWav(state.tunedVocalBuffer) });
      }
      var archive = zip.buildZip(entries);
      triggerDownload(archive, exportBaseName() + "_daw_bundle.zip", "application/zip");
      setStatus(
        "exportStatus",
        "Exported DAW bundle (" + entries.length + " files, " + (archive.length / (1024 * 1024)).toFixed(2) + " MB).",
        "ok"
      );
    }).catch(function (err) {
      setStatus("exportStatus", "Bundle export failed: " + err.message, "err");
    }).finally(function () {
      btn.disabled = false;
    });
  }

  function populateKeys() {
    var sel = $("selKey");
    midi.KEYS.forEach(function (k, idx) {
      var opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = k;
      if (k === "F#") opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function init() {
    populateKeys();
    buildStemMixer();
    updateValueLabels();
    regenerateArrangement(true);

    var regenIds = ["selKey", "selScale", "rngBpm", "selBars", "inpSeed", "rngHouse", "rngTrap", "rngCloud", "rngRock"];
    regenIds.forEach(function (id) {
      $(id).addEventListener("input", function () {
        updateValueLabels();
        regenerateArrangement(false);
      });
      $(id).addEventListener("change", function () {
        updateValueLabels();
        regenerateArrangement(false);
      });
    });

    ["rngRetune", "rngTuneMix", "rngReverb", "rngDelay", "rngSidechain", "rngOffset", "rngVocalGain"].forEach(function (id) {
      $(id).addEventListener("input", updateValueLabels);
    });

    $("btnRandomSeed").addEventListener("click", function () {
      $("inpSeed").value = String(Math.floor(1000 + Math.random() * 90000));
      regenerateArrangement(false);
    });
    $("btnGenerate").addEventListener("click", function () {
      regenerateArrangement(false);
    });
    $("btnPlay").addEventListener("click", startPlayback);
    $("btnStop").addEventListener("click", stopPlayback);
    $("chkLoop").addEventListener("change", function () {
      state.loopEnabled = $("chkLoop").checked;
    });

    $("inpVocalFile").addEventListener("change", handleVocalUpload);
    $("btnRecord").addEventListener("click", toggleRecord);
    $("btnDemoVocal").addEventListener("click", loadDemoVocal);
    $("btnProcessVocal").addEventListener("click", processVocal);

    $("btnExportZip").addEventListener("click", exportDawBundle);
    $("btnExportMidi").addEventListener("click", exportMidi);
    $("btnExportMaster").addEventListener("click", exportMasterWav);
    $("btnExportVocal").addEventListener("click", exportVocalWav);
    $("btnExportRpp").addEventListener("click", exportReaper);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
