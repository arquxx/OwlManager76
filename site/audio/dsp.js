(function () {
  "use strict";

  function midiToFreq(midi) {
    return 440 * Math.pow(2, (midi - 69) / 12);
  }

  function freqToMidi(freq) {
    return 69 + 12 * Math.log2(freq / 440);
  }

  function createNoiseBuffer(ctx, durationSec) {
    var len = Math.max(1, Math.floor(ctx.sampleRate * durationSec));
    var buf = ctx.createBuffer(1, len, ctx.sampleRate);
    var data = buf.getChannelData(0);
    var seed = 918273;
    for (var i = 0; i < len; i++) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      data[i] = (seed / 2147483648) - 1;
    }
    return buf;
  }

  function createReverbImpulse(ctx, seconds, decay) {
    var len = Math.max(1, Math.floor(ctx.sampleRate * seconds));
    var impulse = ctx.createBuffer(2, len, ctx.sampleRate);
    var seed = 424242;
    for (var ch = 0; ch < 2; ch++) {
      var data = impulse.getChannelData(ch);
      for (var i = 0; i < len; i++) {
        seed = (seed * 1664525 + 1013904223) >>> 0;
        var white = (seed / 2147483648) - 1;
        data[i] = white * Math.pow(1 - i / len, decay);
      }
    }
    return impulse;
  }

  function createDriveCurve(amount) {
    var n = 1024;
    var curve = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var x = (i * 2) / n - 1;
      curve[i] = Math.tanh(x * amount);
    }
    return curve;
  }

  function triggerKick(ctx, out, time, velNorm) {
    var osc = ctx.createOscillator();
    var gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(145, time);
    osc.frequency.exponentialRampToValueAtTime(46, time + 0.09);
    gain.gain.setValueAtTime(0.0001, time);
    gain.gain.linearRampToValueAtTime(0.85 * velNorm, time + 0.005);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.28);
    osc.connect(gain);
    gain.connect(out);
    osc.start(time);
    osc.stop(time + 0.3);
  }

  function triggerNoiseDrum(ctx, noiseBuf, out, time, velNorm, filterType, freq, q, dur) {
    var src = ctx.createBufferSource();
    src.buffer = noiseBuf;
    var filter = ctx.createBiquadFilter();
    filter.type = filterType;
    filter.frequency.setValueAtTime(freq, time);
    filter.Q.setValueAtTime(q, time);
    var gain = ctx.createGain();
    gain.gain.setValueAtTime(0.0001, time);
    gain.gain.linearRampToValueAtTime(velNorm, time + 0.003);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + dur);
    src.connect(filter);
    filter.connect(gain);
    gain.connect(out);
    src.start(time);
    src.stop(time + dur + 0.02);
  }

  function trigger808(ctx, out, driveCurve, time, durSec, midi, glideMidi, velNorm) {
    var osc = ctx.createOscillator();
    var shaper = ctx.createWaveShaper();
    var lp = ctx.createBiquadFilter();
    var gain = ctx.createGain();

    osc.type = "sine";
    var baseFreq = midiToFreq(midi);
    osc.frequency.setValueAtTime(baseFreq * 1.45, time);
    osc.frequency.exponentialRampToValueAtTime(baseFreq, time + 0.035);
    if (glideMidi !== null && glideMidi !== undefined) {
      osc.frequency.setValueAtTime(baseFreq, time + Math.min(0.18, durSec * 0.45));
      osc.frequency.exponentialRampToValueAtTime(midiToFreq(glideMidi), time + durSec * 0.92);
    }

    shaper.curve = driveCurve;
    lp.type = "lowpass";
    lp.frequency.setValueAtTime(280, time);

    gain.gain.setValueAtTime(0.0001, time);
    gain.gain.linearRampToValueAtTime(0.65 * velNorm, time + 0.01);
    gain.gain.setValueAtTime(0.55 * velNorm, time + Math.max(0.04, durSec * 0.72));
    gain.gain.exponentialRampToValueAtTime(0.0001, time + durSec + 0.06);

    osc.connect(shaper);
    shaper.connect(lp);
    lp.connect(gain);
    gain.connect(out);
    osc.start(time);
    osc.stop(time + durSec + 0.08);
  }

  function triggerPadNote(ctx, out, time, durSec, midi, velNorm) {
    var freq = midiToFreq(midi);
    var filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.setValueAtTime(1250, time);
    filter.Q.setValueAtTime(1.1, time);

    var gain = ctx.createGain();
    var attack = Math.min(0.32, durSec * 0.25);
    gain.gain.setValueAtTime(0.0001, time);
    gain.gain.linearRampToValueAtTime(0.11 * velNorm, time + attack);
    gain.gain.setValueAtTime(0.09 * velNorm, time + Math.max(attack + 0.02, durSec * 0.78));
    gain.gain.exponentialRampToValueAtTime(0.0001, time + durSec + 0.25);

    var detunes = [-9, 0, 9];
    for (var i = 0; i < detunes.length; i++) {
      var osc = ctx.createOscillator();
      osc.type = i === 1 ? "triangle" : "sawtooth";
      osc.frequency.setValueAtTime(freq, time);
      osc.detune.setValueAtTime(detunes[i], time);
      osc.connect(filter);
      osc.start(time);
      osc.stop(time + durSec + 0.28);
    }

    filter.connect(gain);
    gain.connect(out);
  }

  function triggerGuitarNote(ctx, out, ampCurve, time, durSec, midi, velNorm, kind) {
    var freq = midiToFreq(midi);
    var osc = ctx.createOscillator();
    osc.type = kind === "lead" ? "sawtooth" : "square";
    osc.frequency.setValueAtTime(freq, time);

    var shaper = ctx.createWaveShaper();
    shaper.curve = ampCurve;

    var cab = ctx.createBiquadFilter();
    cab.type = "lowpass";
    cab.frequency.setValueAtTime(kind === "mute" ? 1100 : (kind === "lead" ? 3100 : 2200), time);
    cab.Q.setValueAtTime(0.9, time);

    var hp = ctx.createBiquadFilter();
    hp.type = "highpass";
    hp.frequency.setValueAtTime(120, time);

    var gain = ctx.createGain();
    var peak = (kind === "lead" ? 0.16 : 0.09) * velNorm;
    var tail = kind === "mute" ? Math.min(0.14, durSec * 0.65) : durSec;
    gain.gain.setValueAtTime(0.0001, time);
    gain.gain.linearRampToValueAtTime(peak, time + 0.008);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + tail + 0.05);

    osc.connect(shaper);
    shaper.connect(cab);
    cab.connect(hp);
    hp.connect(gain);
    gain.connect(out);
    osc.start(time);
    osc.stop(time + tail + 0.07);
  }

  function renderBeatSchedule(ctx, dest, arrangement, stemGains, startTime) {
    var secPerBeat = 60 / arrangement.bpm;
    var noiseBuf = createNoiseBuffer(ctx, 0.5);
    var bassCurve = createDriveCurve(2.4);
    var ampCurve = createDriveCurve(5.5);

    var gHouse = ctx.createGain();
    var gTrap = ctx.createGain();
    var g808 = ctx.createGain();
    var gCloud = ctx.createGain();
    var gRock = ctx.createGain();

    gHouse.gain.value = stemGains.houseDrums !== undefined ? stemGains.houseDrums : 0.9;
    gTrap.gain.value = stemGains.trapDrums !== undefined ? stemGains.trapDrums : 0.85;
    g808.gain.value = stemGains.bass808 !== undefined ? stemGains.bass808 : 0.9;
    gCloud.gain.value = stemGains.cloudPad !== undefined ? stemGains.cloudPad : 0.72;
    gRock.gain.value = stemGains.rockGuitar !== undefined ? stemGains.rockGuitar : 0.75;

    var padReverb = ctx.createConvolver();
    padReverb.buffer = createReverbImpulse(ctx, 2.2, 2.8);
    var padWet = ctx.createGain();
    padWet.gain.value = 0.42;

    gHouse.connect(dest);
    gTrap.connect(dest);
    g808.connect(dest);
    gCloud.connect(dest);
    gCloud.connect(padReverb);
    padReverb.connect(padWet);
    padWet.connect(dest);
    gRock.connect(dest);

    var i, ev, t, d, v;
    var house = arrangement.tracks.houseDrums;
    for (i = 0; i < house.length; i++) {
      ev = house[i];
      t = startTime + ev.beat * secPerBeat;
      v = (ev.vel || 96) / 127;
      if (ev.kind === "kick") {
        triggerKick(ctx, gHouse, t, v);
      } else if (ev.kind === "clap") {
        triggerNoiseDrum(ctx, noiseBuf, gHouse, t, 0.45 * v, "bandpass", 1500, 1.2, 0.14);
      } else {
        triggerNoiseDrum(ctx, noiseBuf, gHouse, t, 0.24 * v, "highpass", 6800, 0.9, 0.16);
      }
    }

    var trap = arrangement.tracks.trapDrums;
    for (i = 0; i < trap.length; i++) {
      ev = trap[i];
      t = startTime + ev.beat * secPerBeat;
      v = (ev.vel || 90) / 127;
      if (ev.kind === "snare") {
        triggerNoiseDrum(ctx, noiseBuf, gTrap, t, 0.56 * v, "bandpass", 2200, 0.9, 0.16);
      } else if (ev.kind === "rim") {
        triggerNoiseDrum(ctx, noiseBuf, gTrap, t, 0.35 * v, "bandpass", 3400, 4.0, 0.05);
      } else {
        triggerNoiseDrum(ctx, noiseBuf, gTrap, t, 0.22 * v, "highpass", 8200, 1.0, 0.045);
      }
    }

    var bass = arrangement.tracks.bass808;
    for (i = 0; i < bass.length; i++) {
      ev = bass[i];
      t = startTime + ev.beat * secPerBeat;
      d = ev.dur * secPerBeat;
      v = (ev.vel || 108) / 127;
      trigger808(ctx, g808, bassCurve, t, d, ev.note, ev.glideTo, v);
    }

    var pad = arrangement.tracks.cloudPad;
    for (i = 0; i < pad.length; i++) {
      ev = pad[i];
      t = startTime + ev.beat * secPerBeat;
      d = ev.dur * secPerBeat;
      v = (ev.vel || 72) / 127;
      triggerPadNote(ctx, gCloud, t, d, ev.note, v);
    }

    var rock = arrangement.tracks.rockGuitar;
    for (i = 0; i < rock.length; i++) {
      ev = rock[i];
      t = startTime + ev.beat * secPerBeat;
      d = ev.dur * secPerBeat;
      v = (ev.vel || 90) / 127;
      triggerGuitarNote(ctx, gRock, ampCurve, t, d, ev.note, v, ev.kind);
    }

    return {
      nodes: [gHouse, gTrap, g808, gCloud, gRock, padReverb, padWet]
    };
  }

  function renderBeatOffline(arrangement, stemGains) {
    var sampleRate = 44100;
    var tailSec = 1.5;
    var length = Math.ceil((arrangement.durationSec + tailSec) * sampleRate);
    var offline = new OfflineAudioContext(2, length, sampleRate);
    var comp = offline.createDynamicsCompressor();
    comp.threshold.value = -10;
    comp.ratio.value = 3.5;
    comp.attack.value = 0.006;
    comp.release.value = 0.14;
    comp.connect(offline.destination);
    renderBeatSchedule(offline, comp, arrangement, stemGains, 0);
    return offline.startRendering();
  }

  function renderMasterOffline(arrangement, stemGains, tunedVocalBuffer, vocalSettings) {
    var sampleRate = 44100;
    var tailSec = 1.5;
    var length = Math.ceil((arrangement.durationSec + tailSec) * sampleRate);
    var offline = new OfflineAudioContext(2, length, sampleRate);
    var comp = offline.createDynamicsCompressor();
    comp.threshold.value = -9;
    comp.ratio.value = 3.0;
    comp.attack.value = 0.005;
    comp.release.value = 0.12;
    comp.connect(offline.destination);

    renderBeatSchedule(offline, comp, arrangement, stemGains, 0);

    if (tunedVocalBuffer) {
      var vSrc = offline.createBufferSource();
      vSrc.buffer = tunedVocalBuffer;
      var vGain = offline.createGain();
      vGain.gain.value = (vocalSettings && vocalSettings.gain !== undefined) ? vocalSettings.gain : 0.95;
      var offsetSec = ((vocalSettings && vocalSettings.offsetMs) ? vocalSettings.offsetMs : 0) / 1000;
      vSrc.connect(vGain);
      vGain.connect(comp);
      if (offsetSec >= 0) {
        vSrc.start(offsetSec);
      } else {
        vSrc.start(0, Math.min(tunedVocalBuffer.duration - 0.01, Math.abs(offsetSec)));
      }
    }
    return offline.startRendering();
  }

  function detectPitchYIN(frame, sampleRate) {
    var n = frame.length;
    var minLag = Math.max(2, Math.floor(sampleRate / 900));
    var maxLag = Math.min(Math.floor(n / 2), Math.floor(sampleRate / 80));
    if (maxLag <= minLag) return { freq: 0, confidence: 0 };

    var energy = 0;
    for (var e = 0; e < n; e++) energy += frame[e] * frame[e];
    var rms = Math.sqrt(energy / n);
    if (rms < 0.008) return { freq: 0, confidence: 0 };

    var diff = new Float32Array(maxLag + 1);
    var cmnd = new Float32Array(maxLag + 1);
    cmnd[0] = 1;
    var runningSum = 0;

    for (var tau = 1; tau <= maxLag; tau++) {
      var sum = 0;
      for (var i = 0; i < maxLag; i++) {
        var delta = frame[i] - frame[i + tau];
        sum += delta * delta;
      }
      diff[tau] = sum;
      runningSum += sum;
      cmnd[tau] = runningSum > 0 ? (diff[tau] * tau) / runningSum : 1;
    }

    var threshold = 0.16;
    var bestTau = -1;
    for (var t = minLag; t < maxLag; t++) {
      if (cmnd[t] < threshold) {
        while (t + 1 < maxLag && cmnd[t + 1] < cmnd[t]) {
          t++;
        }
        bestTau = t;
        break;
      }
    }

    if (bestTau === -1) {
      var minVal = Infinity;
      for (var k = minLag; k <= maxLag; k++) {
        if (cmnd[k] < minVal) {
          minVal = cmnd[k];
          bestTau = k;
        }
      }
      if (minVal > 0.45) {
        return { freq: 0, confidence: 0 };
      }
    }

    var s0 = cmnd[bestTau - 1] !== undefined ? cmnd[bestTau - 1] : cmnd[bestTau];
    var s1 = cmnd[bestTau];
    var s2 = cmnd[bestTau + 1] !== undefined ? cmnd[bestTau + 1] : cmnd[bestTau];
    var denom = 2 * (s0 - 2 * s1 + s2);
    var refinedTau = bestTau;
    if (Math.abs(denom) > 1e-6) {
      refinedTau = bestTau + (s0 - s2) / denom;
    }
    var freq = sampleRate / refinedTau;
    var confidence = Math.max(0, Math.min(1, 1 - s1));
    return { freq: freq, confidence: confidence };
  }

  function tuneVocalBuffer(audioCtx, inputBuffer, opts) {
    var sr = inputBuffer.sampleRate;
    var n = inputBuffer.length;
    var src = inputBuffer.getChannelData(0);
    var outData = new Float32Array(n);
    var weightSum = new Float32Array(n);

    var frameSize = 2048;
    var hop = 512;
    var win = new Float32Array(frameSize);
    for (var w = 0; w < frameSize; w++) {
      win[w] = 0.5 * (1 - Math.cos((2 * Math.PI * w) / (frameSize - 1)));
    }

    var keyIndex = opts.keyIndex !== undefined ? opts.keyIndex : 0;
    var scale = opts.scale || "minor";
    var retuneSpeed = opts.retuneSpeed !== undefined ? opts.retuneSpeed : 0.82;
    var tuneMix = opts.tuneMix !== undefined ? opts.tuneMix : 0.9;
    var midiApi = window.F76AudioMidi;

    var smoothedRatio = 1.0;
    var voicedFrames = 0;
    var totalAbsCents = 0;
    var minMidi = 999;
    var maxMidi = -999;

    var frameBuf = new Float32Array(frameSize);
    var stepCount = Math.max(1, Math.floor((n - frameSize) / hop) + 1);

    for (var s = 0; s < stepCount; s++) {
      var pos = s * hop;
      for (var i = 0; i < frameSize; i++) {
        frameBuf[i] = src[pos + i] || 0;
      }

      var pitch = detectPitchYIN(frameBuf, sr);
      var targetRatio = 1.0;

      if (pitch.freq >= 80 && pitch.freq <= 900 && pitch.confidence >= 0.5) {
        var midiVal = freqToMidi(pitch.freq);
        var snappedMidi = midiApi.snapMidiToScale(midiVal, keyIndex, scale);
        var targetFreq = midiToFreq(snappedMidi);
        targetRatio = Math.max(0.75, Math.min(1.33, targetFreq / pitch.freq));

        var centsDiff = Math.abs((snappedMidi - midiVal) * 100);
        voicedFrames++;
        totalAbsCents += centsDiff;
        if (snappedMidi < minMidi) minMidi = snappedMidi;
        if (snappedMidi > maxMidi) maxMidi = snappedMidi;
      }

      var alpha = 0.15 + 0.85 * Math.pow(retuneSpeed, 1.4);
      smoothedRatio = smoothedRatio + alpha * (targetRatio - smoothedRatio);

      var half = frameSize / 2;
      for (var j = 0; j < frameSize; j++) {
        var outIdx = pos + j;
        if (outIdx >= n) break;
        var windowVal = win[j];
        var readPos = half + (j - half) * smoothedRatio;
        var r0 = Math.floor(readPos);
        var frac = readPos - r0;
        var sA = (r0 >= 0 && r0 < frameSize) ? frameBuf[r0] : 0;
        var sB = (r0 + 1 >= 0 && r0 + 1 < frameSize) ? frameBuf[r0 + 1] : 0;
        var shifted = sA + (sB - sA) * frac;
        outData[outIdx] += shifted * windowVal;
        weightSum[outIdx] += windowVal;
      }
    }

    var finalBuf = audioCtx.createBuffer(1, n, sr);
    var dst = finalBuf.getChannelData(0);
    for (var k = 0; k < n; k++) {
      var wet = weightSum[k] > 1e-4 ? outData[k] / weightSum[k] : src[k];
      dst[k] = src[k] * (1 - tuneMix) + wet * tuneMix;
    }

    return {
      buffer: finalBuf,
      stats: {
        voicedFrames: voicedFrames,
        avgCorrectionCents: voicedFrames > 0 ? Math.round(totalAbsCents / voicedFrames) : 0,
        minNote: voicedFrames > 0 ? midiApi.midiToName(minMidi) : "-",
        maxNote: voicedFrames > 0 ? midiApi.midiToName(maxMidi) : "-"
      }
    };
  }

  function applyVocalFxOffline(tunedBuffer, arrangement, fxOpts) {
    var sr = 44100;
    var tailSec = 1.6;
    var totalSec = Math.max(arrangement.durationSec, tunedBuffer.duration) + tailSec;
    var offline = new OfflineAudioContext(2, Math.ceil(totalSec * sr), sr);

    var src = offline.createBufferSource();
    src.buffer = tunedBuffer;

    var hp = offline.createBiquadFilter();
    hp.type = "highpass";
    hp.frequency.value = 95;

    var presence = offline.createBiquadFilter();
    presence.type = "highshelf";
    presence.frequency.value = 4500;
    presence.gain.value = 3.0;

    var comp = offline.createDynamicsCompressor();
    comp.threshold.value = -18;
    comp.ratio.value = 4.0;
    comp.attack.value = 0.008;
    comp.release.value = 0.12;

    var duck = offline.createGain();
    duck.gain.setValueAtTime(1.0, 0);
    var scAmount = Math.max(0, Math.min(1, fxOpts.sidechain !== undefined ? fxOpts.sidechain : 0.35));
    if (scAmount > 0.02) {
      var secPerBeat = 60 / arrangement.bpm;
      var kicks = arrangement.tracks.houseDrums;
      for (var i = 0; i < kicks.length; i++) {
        if (kicks[i].kind !== "kick") continue;
        var kt = kicks[i].beat * secPerBeat;
        var floor = Math.max(0.25, 1.0 - scAmount * 0.55);
        duck.gain.setValueAtTime(1.0, Math.max(0, kt - 0.004));
        duck.gain.linearRampToValueAtTime(floor, kt + 0.015);
        duck.gain.exponentialRampToValueAtTime(1.0, kt + 0.18);
      }
    }

    var dryGain = offline.createGain();
    dryGain.gain.value = 0.92;

    var reverb = offline.createConvolver();
    reverb.buffer = createReverbImpulse(offline, 2.4, 2.6);
    var revGain = offline.createGain();
    revGain.gain.value = Math.max(0, Math.min(1, fxOpts.reverb !== undefined ? fxOpts.reverb : 0.35)) * 0.65;

    var delay = offline.createDelay(2.0);
    delay.delayTime.value = Math.min(1.5, (60 / arrangement.bpm) * 0.75);
    var delFb = offline.createGain();
    delFb.gain.value = 0.28;
    var delGain = offline.createGain();
    delGain.gain.value = Math.max(0, Math.min(1, fxOpts.delay !== undefined ? fxOpts.delay : 0.25)) * 0.45;
    var delFilter = offline.createBiquadFilter();
    delFilter.type = "lowpass";
    delFilter.frequency.value = 2800;

    src.connect(hp);
    hp.connect(presence);
    presence.connect(comp);
    comp.connect(duck);

    duck.connect(dryGain);
    dryGain.connect(offline.destination);

    duck.connect(reverb);
    reverb.connect(revGain);
    revGain.connect(offline.destination);

    duck.connect(delay);
    delay.connect(delFilter);
    delFilter.connect(delFb);
    delFb.connect(delay);
    delFilter.connect(delGain);
    delGain.connect(offline.destination);

    src.start(0);
    return offline.startRendering();
  }

  function generateDemoVocal(audioCtx, arrangement) {
    var sr = audioCtx.sampleRate;
    var secPerBeat = 60 / arrangement.bpm;
    var lenBeats = Math.min(16, arrangement.totalBeats);
    var durSec = lenBeats * secPerBeat;
    var buf = audioCtx.createBuffer(1, Math.ceil(durSec * sr), sr);
    var data = buf.getChannelData(0);
    var scaleNotes = window.F76AudioMidi.getScaleMidiNotes(arrangement.keyIndex, arrangement.scale, 57, 72);
    var detuneCents = [32, -28, 36, -24, 29, -34, 25, -31];
    var stepBeats = 2;
    var steps = Math.floor(lenBeats / stepBeats);
    var phase = 0;

    for (var s = 0; s < steps; s++) {
      var midi = scaleNotes[s % scaleNotes.length];
      var detuned = midi + (detuneCents[s % detuneCents.length] / 100);
      var freq = midiToFreq(detuned);
      var startIdx = Math.floor(s * stepBeats * secPerBeat * sr);
      var endIdx = Math.min(data.length, Math.floor((s + 1) * stepBeats * secPerBeat * sr));
      var segLen = endIdx - startIdx;
      for (var i = 0; i < segLen; i++) {
        var t = i / sr;
        var vib = 1 + 0.004 * Math.sin(2 * Math.PI * 5.2 * t);
        phase += (2 * Math.PI * freq * vib) / sr;
        var env = Math.min(1, i / (sr * 0.03)) * Math.min(1, (segLen - i) / (sr * 0.08));
        var voice = 0.55 * Math.sin(phase) + 0.25 * Math.sin(phase * 2) + 0.14 * Math.sin(phase * 3);
        data[startIdx + i] = voice * env * 0.65;
      }
    }
    return buf;
  }

  window.F76AudioDsp = {
    midiToFreq: midiToFreq,
    freqToMidi: freqToMidi,
    renderBeatSchedule: renderBeatSchedule,
    renderBeatOffline: renderBeatOffline,
    renderMasterOffline: renderMasterOffline,
    detectPitchYIN: detectPitchYIN,
    tuneVocalBuffer: tuneVocalBuffer,
    applyVocalFxOffline: applyVocalFxOffline,
    generateDemoVocal: generateDemoVocal
  };
})();
