(function (root) {
  "use strict";

  var KEYS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
  var SCALES = {
    minor: [0, 2, 3, 5, 7, 8, 10],
    harmonic_minor: [0, 2, 3, 5, 7, 8, 11],
    dorian: [0, 2, 3, 5, 7, 9, 10],
    phrygian: [0, 1, 3, 5, 7, 8, 10]
  };

  var SCALE_LABELS = {
    minor: "Natural Minor",
    harmonic_minor: "Harmonic Minor",
    dorian: "Dorian",
    phrygian: "Phrygian"
  };

  var PROGRESSIONS = [
    [0, 5, 2, 6],
    [0, 6, 5, 4],
    [0, 3, 5, 6],
    [0, 5, 3, 4],
    [0, 2, 6, 5]
  ];

  function mulberry32(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) >>> 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function clamp(val, min, max) {
    return val < min ? min : (val > max ? max : val);
  }

  function getScaleIntervals(scaleName) {
    return SCALES[scaleName] || SCALES.minor;
  }

  function getScaleMidiNotes(rootIndex, scaleName, minMidi, maxMidi) {
    var lo = minMidi === undefined ? 24 : minMidi;
    var hi = maxMidi === undefined ? 96 : maxMidi;
    var intervals = getScaleIntervals(scaleName);
    var notes = [];
    for (var m = lo; m <= hi; m++) {
      var pc = ((m - rootIndex) % 12 + 12) % 12;
      if (intervals.indexOf(pc) !== -1) {
        notes.push(m);
      }
    }
    return notes;
  }

  function snapMidiToScale(midiFloat, rootIndex, scaleName) {
    var intervals = getScaleIntervals(scaleName);
    var best = Math.round(midiFloat);
    var bestDist = Infinity;
    var center = Math.round(midiFloat);
    for (var m = center - 2; m <= center + 2; m++) {
      var pc = ((m - rootIndex) % 12 + 12) % 12;
      if (intervals.indexOf(pc) !== -1) {
        var dist = Math.abs(m - midiFloat);
        if (dist < bestDist) {
          bestDist = dist;
          best = m;
        }
      }
    }
    return best;
  }

  function midiToName(midi) {
    var n = Math.round(midi);
    var name = KEYS[((n % 12) + 12) % 12];
    var oct = Math.floor(n / 12) - 1;
    return name + oct;
  }

  function degreeToChord(rootIndex, scaleName, degree, octaveBase) {
    var intervals = getScaleIntervals(scaleName);
    var degCount = intervals.length;
    function scalePitch(d) {
      var oct = Math.floor(d / degCount);
      var idx = ((d % degCount) + degCount) % degCount;
      return (octaveBase + oct + 1) * 12 + rootIndex + intervals[idx];
    }
    var r = scalePitch(degree);
    var third = scalePitch(degree + 2);
    var fifth = scalePitch(degree + 4);
    var seventh = scalePitch(degree + 6);
    var ninth = scalePitch(degree + 8);
    return {
      root: r,
      triad: [r, third, fifth],
      voicing: [r, fifth, seventh, third + 12, ninth],
      powerChord: [r - 12, fifth - 12, r],
      label: midiToName(r).replace(/-?\d+$/, "") + ((third - r) === 3 ? "m" : "")
    };
  }

  function buildSections(bars) {
    if (bars >= 32) {
      return [
        { name: "Intro", startBar: 0, bars: 4, energy: 0.45 },
        { name: "Verse", startBar: 4, bars: 8, energy: 0.72 },
        { name: "Drop", startBar: 12, bars: 8, energy: 1.0 },
        { name: "Bridge", startBar: 20, bars: 4, energy: 0.65 },
        { name: "Drop 2", startBar: 24, bars: 4, energy: 1.0 },
        { name: "Outro", startBar: 28, bars: 4, energy: 0.35 }
      ];
    }
    return [
      { name: "Intro", startBar: 0, bars: 2, energy: 0.45 },
      { name: "Verse", startBar: 2, bars: 4, energy: 0.72 },
      { name: "Drop", startBar: 6, bars: 4, energy: 1.0 },
      { name: "Bridge", startBar: 10, bars: 4, energy: 0.65 },
      { name: "Outro", startBar: 14, bars: 2, energy: 0.35 }
    ];
  }

  function sectionAtBar(sections, bar) {
    for (var i = 0; i < sections.length; i++) {
      var s = sections[i];
      if (bar >= s.startBar && bar < s.startBar + s.bars) {
        return s;
      }
    }
    return sections[sections.length - 1];
  }

  function generateArrangement(config) {
    var keyIndex = clamp(Number(config.keyIndex) || 0, 0, 11);
    var scale = SCALES[config.scale] ? config.scale : "minor";
    var bpm = clamp(Number(config.bpm) || 132, 85, 175);
    var bars = Number(config.bars) >= 32 ? 32 : 16;
    var seed = (Number(config.seed) >>> 0) || 7601;
    var blendIn = config.blend || {};
    var blend = {
      house: clamp(blendIn.house === undefined ? 0.75 : Number(blendIn.house), 0, 1),
      trap: clamp(blendIn.trap === undefined ? 0.85 : Number(blendIn.trap), 0, 1),
      cloud: clamp(blendIn.cloud === undefined ? 0.8 : Number(blendIn.cloud), 0, 1),
      rock: clamp(blendIn.rock === undefined ? 0.7 : Number(blendIn.rock), 0, 1)
    };

    var rand = mulberry32(seed);
    var sections = buildSections(bars);
    var prog = PROGRESSIONS[Math.floor(rand() * PROGRESSIONS.length)];
    var chords = [];
    for (var b = 0; b < bars; b++) {
      var deg = prog[b % prog.length];
      chords.push(degreeToChord(keyIndex, scale, deg, 3));
    }

    var houseDrums = [];
    var trapDrums = [];
    var bass808 = [];
    var cloudPad = [];
    var rockGuitar = [];

    for (var bar = 0; bar < bars; bar++) {
      var sec = sectionAtBar(sections, bar);
      var chord = chords[bar];
      var barBeat = bar * 4;
      var isIntro = sec.name === "Intro";
      var isOutro = sec.name === "Outro";
      var isDrop = sec.name.indexOf("Drop") === 0;
      var isBridge = sec.name === "Bridge";

      // 1. House drums: 4-on-the-floor kick, offbeat open hat, clap on 2 & 4
      if (blend.house > 0.05 && !isIntro && !isOutro) {
        var kickGain = (isBridge ? 0.65 : 1.0) * (0.45 + 0.55 * blend.house);
        for (var beat = 0; beat < 4; beat++) {
          if (!isBridge || beat === 0 || beat === 2) {
            houseDrums.push({
              beat: barBeat + beat,
              dur: 0.25,
              note: 36,
              vel: Math.round(clamp(108 * kickGain, 40, 127)),
              kind: "kick"
            });
          }
          houseDrums.push({
            beat: barBeat + beat + 0.5,
            dur: 0.2,
            note: 46,
            vel: Math.round(clamp((isDrop ? 84 : 62) * (0.4 + 0.6 * blend.house), 28, 120)),
            kind: "openhat"
          });
        }
        if (isDrop || sec.name === "Verse") {
          houseDrums.push({ beat: barBeat + 1, dur: 0.2, note: 39, vel: Math.round(98 * (0.4 + 0.6 * blend.house)), kind: "clap" });
          houseDrums.push({ beat: barBeat + 3, dur: 0.2, note: 39, vel: Math.round(102 * (0.4 + 0.6 * blend.house)), kind: "clap" });
        }
      } else if (blend.house > 0.25 && isIntro && bar === bars / 2) {
        houseDrums.push({ beat: barBeat + 3.5, dur: 0.25, note: 36, vel: 85, kind: "kick" });
      }

      // 2. Trap drums: snare/rim + 16th/32nd hi-hat rolls & triplet bursts
      if (blend.trap > 0.05) {
        if (!isIntro && !isOutro) {
          trapDrums.push({
            beat: barBeat + 2,
            dur: 0.2,
            note: 38,
            vel: Math.round(clamp((isDrop ? 116 : 96) * (0.45 + 0.55 * blend.trap), 40, 127)),
            kind: "snare"
          });
          if (rand() < 0.35 + blend.trap * 0.25) {
            trapDrums.push({
              beat: barBeat + 3.5,
              dur: 0.12,
              note: 37,
              vel: Math.round(64 + rand() * 24),
              kind: "rim"
            });
          }
        }
        var hatStep = isIntro || isOutro ? 0.5 : 0.25;
        for (var t = 0; t < 4; t += hatStep) {
          var isRoll = !isIntro && !isOutro && rand() < (0.12 + 0.22 * blend.trap * sec.energy);
          if (isRoll) {
            var subdiv = rand() < 0.5 ? 3 : 4;
            for (var r = 0; r < subdiv; r++) {
              trapDrums.push({
                beat: barBeat + t + (r * hatStep) / subdiv,
                dur: hatStep / subdiv,
                note: 42,
                vel: Math.round(clamp((52 + r * 14) * (0.4 + 0.6 * blend.trap), 30, 118)),
                kind: "hat"
              });
            }
          } else {
            var accent = (t % 1 === 0) ? 78 : 54;
            trapDrums.push({
              beat: barBeat + t,
              dur: hatStep * 0.75,
              note: 42,
              vel: Math.round(clamp((accent + (rand() * 14 - 7)) * (0.35 + 0.65 * blend.trap), 24, 112)),
              kind: "hat"
            });
          }
        }
      }

      // 3. 808 Bass with root locks & glide notes
      if (blend.trap > 0.05 && !isIntro) {
        var rootSub = chord.root - 24;
        while (rootSub < 28) rootSub += 12;
        while (rootSub > 44) rootSub -= 12;
        var hits = isOutro ? [0] : (isBridge ? [0, 2.5] : [0, 1.5, 2.75]);
        for (var h = 0; h < hits.length; h++) {
          var pos = hits[h];
          var dur = h === hits.length - 1 ? Math.max(0.5, 4 - pos - 0.1) : (hits[h + 1] - pos - 0.05);
          var glideTo = null;
          if (isDrop && h === hits.length - 1 && rand() < 0.55) {
            glideTo = rootSub + (rand() < 0.5 ? 12 : 7);
          } else if (isDrop && h === 1 && rand() < 0.35) {
            glideTo = rootSub + 12;
          }
          bass808.push({
            beat: barBeat + pos,
            dur: dur,
            note: rootSub,
            glideTo: glideTo,
            vel: Math.round(clamp((isOutro ? 75 : 112) * (0.4 + 0.6 * blend.trap), 35, 127)),
            kind: "808"
          });
        }
      }

      // 4. Cloud Rap atmospheric pad voicings
      if (blend.cloud > 0.05) {
        var padVel = Math.round(clamp((isIntro || isBridge ? 88 : 74) * (0.35 + 0.65 * blend.cloud), 26, 112));
        for (var v = 0; v < chord.voicing.length; v++) {
          cloudPad.push({
            beat: barBeat,
            dur: 3.9,
            note: chord.voicing[v],
            vel: Math.max(24, padVel - v * 4),
            kind: "pad"
          });
        }
      }

      // 5. Rock power chords & lead riff
      if (blend.rock > 0.05 && (!isIntro || bar >= 1) && !isOutro) {
        var rPattern = isDrop ? [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5] : (isBridge ? [0, 2] : [0, 1.5, 2, 3.5]);
        var gScale = getScaleMidiNotes(keyIndex, scale, 60, 79);
        for (var gp = 0; gp < rPattern.length; gp++) {
          var stepBeat = barBeat + rPattern[gp];
          var isAccent = (rPattern[gp] % 1 === 0);
          var gVel = Math.round(clamp((isDrop ? (isAccent ? 112 : 84) : 78) * (0.4 + 0.6 * blend.rock), 28, 124));
          var pcNotes = isDrop ? chord.powerChord : chord.powerChord.slice(0, 2);
          for (var pc = 0; pc < pcNotes.length; pc++) {
            rockGuitar.push({
              beat: stepBeat,
              dur: isBridge ? 1.85 : 0.42,
              note: pcNotes[pc],
              vel: gVel,
              kind: isDrop ? "power" : "mute"
            });
          }
        }
        if ((isDrop || isBridge) && gScale.length >= 5) {
          var riffSteps = [0, 0.75, 1.5, 2, 2.75, 3.5];
          for (var rf = 0; rf < riffSteps.length; rf++) {
            if (rand() < 0.78) {
              var idx = Math.floor(rand() * Math.min(7, gScale.length));
              rockGuitar.push({
                beat: barBeat + riffSteps[rf],
                dur: 0.45,
                note: gScale[idx],
                vel: Math.round(clamp((88 + rand() * 22) * (0.4 + 0.6 * blend.rock), 36, 122)),
                kind: "lead"
              });
            }
          }
        }
      }
    }

    var uniqueLabels = chords.slice(0, 4).map(function (c) { return c.label; });

    return {
      keyIndex: keyIndex,
      keyName: KEYS[keyIndex],
      scale: scale,
      scaleLabel: SCALE_LABELS[scale],
      bpm: bpm,
      bars: bars,
      totalBeats: bars * 4,
      durationSec: (bars * 4 * 60) / bpm,
      seed: seed,
      blend: blend,
      sections: sections,
      chords: chords,
      progressionLabel: uniqueLabels.join(" - "),
      tracks: {
        houseDrums: houseDrums,
        trapDrums: trapDrums,
        bass808: bass808,
        cloudPad: cloudPad,
        rockGuitar: rockGuitar
      }
    };
  }

  function writeVlq(value) {
    var v = Math.max(0, Math.round(value));
    var buf = [v & 0x7f];
    v >>= 7;
    while (v > 0) {
      buf.unshift((v & 0x7f) | 0x80);
      v >>= 7;
    }
    return buf;
  }

  function asciiBytes(str) {
    var out = [];
    for (var i = 0; i < str.length; i++) {
      out.push(str.charCodeAt(i) & 0x7f);
    }
    return out;
  }

  function u32be(n) {
    return [(n >>> 24) & 0xff, (n >>> 16) & 0xff, (n >>> 8) & 0xff, n & 0xff];
  }

  function u16be(n) {
    return [(n >>> 8) & 0xff, n & 0xff];
  }

  function buildTrackChunk(events) {
    events.sort(function (a, b) {
      if (a.tick !== b.tick) return a.tick - b.tick;
      return a.order - b.order;
    });
    var bytes = [];
    var lastTick = 0;
    for (var i = 0; i < events.length; i++) {
      var ev = events[i];
      var delta = Math.max(0, ev.tick - lastTick);
      lastTick = ev.tick;
      var vlq = writeVlq(delta);
      for (var v = 0; v < vlq.length; v++) bytes.push(vlq[v]);
      for (var d = 0; d < ev.data.length; d++) bytes.push(ev.data[d]);
    }
    bytes.push(0x00, 0xff, 0x2f, 0x00);
    return [].concat(asciiBytes("MTrk"), u32be(bytes.length), bytes);
  }

  function noteEventsToMidi(notes, channel, ppq, program, trackName) {
    var events = [];
    var nameBytes = asciiBytes(trackName);
    events.push({ tick: 0, order: 0, data: [0xff, 0x03, nameBytes.length].concat(nameBytes) });
    if (program !== null && program !== undefined) {
      events.push({ tick: 0, order: 1, data: [0xc0 | (channel & 0x0f), program & 0x7f] });
    }
    for (var i = 0; i < notes.length; i++) {
      var n = notes[i];
      var startTick = Math.round(n.beat * ppq);
      var endTick = Math.max(startTick + 1, Math.round((n.beat + n.dur) * ppq));
      var pitch = clamp(Math.round(n.note), 0, 127);
      var vel = clamp(Math.round(n.vel || 96), 1, 127);
      events.push({ tick: startTick, order: 3, data: [0x90 | (channel & 0x0f), pitch, vel] });
      events.push({ tick: endTick, order: 2, data: [0x80 | (channel & 0x0f), pitch, 0] });
    }
    return buildTrackChunk(events);
  }

  function buildMidiFile(arrangement) {
    var ppq = 480;
    var mpqn = Math.round(60000000 / arrangement.bpm);
    var metaEvents = [];
    var titleBytes = asciiBytes("F76 Audio Lab - " + arrangement.keyName + " " + arrangement.scaleLabel);
    metaEvents.push({ tick: 0, order: 0, data: [0xff, 0x03, titleBytes.length].concat(titleBytes) });
    metaEvents.push({
      tick: 0,
      order: 1,
      data: [0xff, 0x51, 0x03, (mpqn >>> 16) & 0xff, (mpqn >>> 8) & 0xff, mpqn & 0xff]
    });
    metaEvents.push({ tick: 0, order: 1, data: [0xff, 0x58, 0x04, 4, 2, 24, 8] });

    for (var i = 0; i < arrangement.sections.length; i++) {
      var sec = arrangement.sections[i];
      var mBytes = asciiBytes(sec.name);
      metaEvents.push({
        tick: Math.round(sec.startBar * 4 * ppq),
        order: 2,
        data: [0xff, 0x06, mBytes.length].concat(mBytes)
      });
    }

    var tracks = [
      buildTrackChunk(metaEvents),
      noteEventsToMidi(arrangement.tracks.houseDrums, 9, ppq, null, "House Drums"),
      noteEventsToMidi(arrangement.tracks.trapDrums, 9, ppq, null, "Trap Drums"),
      noteEventsToMidi(arrangement.tracks.bass808, 0, ppq, 38, "808 Bass"),
      noteEventsToMidi(arrangement.tracks.cloudPad, 1, ppq, 89, "Cloud Pad"),
      noteEventsToMidi(arrangement.tracks.rockGuitar, 2, ppq, 30, "Rock Guitar")
    ];

    var header = [].concat(
      asciiBytes("MThd"),
      u32be(6),
      u16be(1),
      u16be(tracks.length),
      u16be(ppq)
    );

    var totalLen = header.length;
    for (var t = 0; t < tracks.length; t++) totalLen += tracks[t].length;
    var out = new Uint8Array(totalLen);
    var offset = 0;
    out.set(header, offset);
    offset += header.length;
    for (var k = 0; k < tracks.length; k++) {
      out.set(tracks[k], offset);
      offset += tracks[k].length;
    }
    return out;
  }

  function buildReaperProject(arrangement, hasVocal) {
    var secPerBar = (4 * 60) / arrangement.bpm;
    var lenSec = (arrangement.durationSec).toFixed(4);
    var lines = [];
    lines.push('<REAPER_PROJECT 0.1 "7.0" 1735588800');
    lines.push("  TEMPO " + arrangement.bpm + " 4 4");
    lines.push("  SAMPLERATE 44100 0 0");
    for (var i = 0; i < arrangement.sections.length; i++) {
      var s = arrangement.sections[i];
      var pos = (s.startBar * secPerBar).toFixed(4);
      lines.push("  MARKER " + (i + 1) + " " + pos + ' "' + s.name + '" 0 0 1');
    }
    lines.push("  <TRACK");
    lines.push('    NAME "Beat Mix (Stereo Preview)"');
    lines.push("    VOLPAN 0.9 0 -1 -1 1");
    lines.push("    <ITEM");
    lines.push("      POSITION 0");
    lines.push("      LENGTH " + lenSec);
    lines.push('      NAME "beat_mix.wav"');
    lines.push("      <SOURCE WAVE");
    lines.push('        FILE "stems/beat_mix.wav"');
    lines.push("      >");
    lines.push("    >");
    lines.push("  >");
    if (hasVocal) {
      lines.push("  <TRACK");
      lines.push('    NAME "Vocal (Key-Locked Tuned)"');
      lines.push("    VOLPAN 1.0 0 -1 -1 1");
      lines.push("    <ITEM");
      lines.push("      POSITION 0");
      lines.push("      LENGTH " + lenSec);
      lines.push('      NAME "vocal_tuned.wav"');
      lines.push("      <SOURCE WAVE");
      lines.push('        FILE "stems/vocal_tuned.wav"');
      lines.push("      >");
      lines.push("    >");
      lines.push("  >");
    }
    lines.push("  <TRACK");
    lines.push('    NAME "Hybrid MIDI (All Parts)"');
    lines.push("    VOLPAN 0.85 0 -1 -1 1");
    lines.push("    <ITEM");
    lines.push("      POSITION 0");
    lines.push("      LENGTH " + lenSec);
    lines.push('      NAME "beat.mid"');
    lines.push("      <SOURCE MIDI");
    lines.push('        FILE "beat.mid"');
    lines.push("      >");
    lines.push("    >");
    lines.push("  >");
    lines.push(">");
    return lines.join("\n") + "\n";
  }

  function buildFlpScript(arrangement) {
    return [
      "#!/usr/bin/env python3",
      '"""Patch a base FL Studio template .flp with this bundle metadata and BPM.',
      "",
      "Install: pip install pyflp-community",
      "Usage:   python scripts/make_flp.py --template base.flp --out project.flp",
      '"""',
      "import argparse",
      "import shutil",
      "from pathlib import Path",
      "",
      "BPM = " + arrangement.bpm,
      'KEY_NAME = "' + arrangement.keyName + '"',
      'SCALE_NAME = "' + arrangement.scaleLabel + '"',
      'PROGRESSION = "' + arrangement.progressionLabel + '"',
      "",
      "",
      "def main() -> None:",
      "    parser = argparse.ArgumentParser(description='Create an FL Studio project from this bundle.')",
      "    parser.add_argument('--template', required=True, help='Path to your base .flp template')",
      "    parser.add_argument('--out', default='f76_hybrid_beat.flp', help='Output .flp path')",
      "    args = parser.parse_args()",
      "",
      "    try:",
      "        import pyflp",
      "    except ImportError as exc:",
      "        raise SystemExit('Missing pyflp-community. Run: pip install pyflp-community') from exc",
      "",
      "    out_path = Path(args.out).resolve()",
      "    out_dir = out_path.parent",
      "    out_dir.mkdir(parents=True, exist_ok=True)",
      "    bundle_root = Path(__file__).resolve().parent.parent",
      "",
      "    project = pyflp.parse(args.template)",
      "    if hasattr(project, 'tempo'):",
      "        project.tempo = float(BPM)",
      "    elif hasattr(project, 'misc') and hasattr(project.misc, 'tempo'):",
      "        project.misc.tempo = float(BPM)",
      "    if hasattr(project, 'title'):",
      "        project.title = f'F76 Audio Lab ({KEY_NAME} {SCALE_NAME})'",
      "    if hasattr(project, 'comments'):",
      "        project.comments = f'BPM: {BPM} | Key: {KEY_NAME} {SCALE_NAME} | Chords: {PROGRESSION}'",
      "    pyflp.save(project, out_path)",
      "",
      "    midi_src = bundle_root / 'beat.mid'",
      "    if midi_src.exists():",
      "        shutil.copy2(midi_src, out_dir / 'beat.mid')",
      "    stems_src = bundle_root / 'stems'",
      "    if stems_src.exists():",
      "        shutil.copytree(stems_src, out_dir / 'stems', dirs_exist_ok=True)",
      "",
      "    print(f'Saved FL Studio project: {out_path}')",
      "    print('Open the .flp in FL Studio, then drag beat.mid and stems/*.wav onto the Playlist.')",
      "",
      "",
      "if __name__ == '__main__':",
      "    main()",
      ""
    ].join("\n");
  }

  function buildLogicScript(arrangement) {
    return [
      "#!/usr/bin/env python3",
      '"""Build a native Logic Pro .logicx bundle on macOS from beat.mid and stems/.',
      "",
      "Install: pip install LogicProFormatWriter  (or clone from GitHub)",
      "Usage:   python3 scripts/make_logicx.py --out F76Hybrid.logicx",
      '"""',
      "import argparse",
      "import inspect",
      "from pathlib import Path",
      "",
      "BPM = " + arrangement.bpm,
      'KEY_NAME = "' + arrangement.keyName + '"',
      'SCALE_NAME = "' + arrangement.scaleLabel + '"',
      "",
      "",
      "def main() -> None:",
      "    parser = argparse.ArgumentParser(description='Create a Logic Pro .logicx bundle from this export.')",
      "    parser.add_argument('--out', default='f76_hybrid_beat.logicx', help='Output .logicx path')",
      "    args = parser.parse_args()",
      "",
      "    bundle_root = Path(__file__).resolve().parent.parent",
      "    midi_path = bundle_root / 'beat.mid'",
      "    stems_dir = bundle_root / 'stems'",
      "    stems = sorted(str(p) for p in stems_dir.glob('*.wav')) if stems_dir.exists() else []",
      "",
      "    try:",
      "        import logicx",
      "    except ImportError as exc:",
      "        raise SystemExit(",
      "            'LogicProFormatWriter (logicx) is not installed. '",
      "            'Drag beat.mid and stems/*.wav directly into Logic Pro, or install LogicProFormatWriter.'",
      "        ) from exc",
      "",
      "    writer = getattr(logicx, 'create_project', None) or getattr(logicx, 'write_project', None)",
      "    if writer is None:",
      "        raise SystemExit('Installed logicx module API differs; inspect dir(logicx) and pass midi_path + stems.')",
      "",
      "    sig = inspect.signature(writer)",
      "    kwargs = {'output_path': args.out, 'midi_path': str(midi_path), 'stems': stems, 'tempo': BPM}",
      "    filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}",
      "    writer(**filtered)",
      "    print(f'Created Logic Pro project: {args.out} ({BPM} BPM, {KEY_NAME} {SCALE_NAME})')",
      "",
      "",
      "if __name__ == '__main__':",
      "    main()",
      ""
    ].join("\n");
  }

  function buildReadme(arrangement, hasVocal) {
    var lines = [
      "F76.ONLINE Audio Lab - Export Bundle",
      "====================================",
      "",
      "BPM:         " + arrangement.bpm,
      "Key / Scale: " + arrangement.keyName + " " + arrangement.scaleLabel,
      "Bars:        " + arrangement.bars,
      "Seed:        " + arrangement.seed,
      "Chords:      " + arrangement.progressionLabel,
      "Genre Blend: House " + Math.round(arrangement.blend.house * 100) +
        "% | Trap " + Math.round(arrangement.blend.trap * 100) +
        "% | Cloud " + Math.round(arrangement.blend.cloud * 100) +
        "% | Rock " + Math.round(arrangement.blend.rock * 100) + "%",
      "",
      "Arrangement Map:",
    ];
    for (var i = 0; i < arrangement.sections.length; i++) {
      var s = arrangement.sections[i];
      lines.push("  - Bar " + (s.startBar + 1) + "-" + (s.startBar + s.bars) + ": " + s.name);
    }
    lines.push(
      "",
      "Contents:",
      "  beat.mid               Multi-track Type-1 MIDI with tempo & section markers",
      "  project.rpp            Ready-to-open REAPER project (Win/Mac)",
      "  stems/beat_mix.wav     Stereo preview render of the generated beat"
    );
    if (hasVocal) {
      lines.push("  stems/vocal_tuned.wav  Key-locked tuned + FX processed vocal stem");
    }
    lines.push(
      "  scripts/make_flp.py    Patches a base FL Studio .flp template via pyflp-community",
      "  scripts/make_logicx.py Builds a native macOS .logicx bundle via LogicProFormatWriter",
      "",
      "Quick Open:",
      "  REAPER:      Open project.rpp directly.",
      "  FL Studio:   Run scripts/make_flp.py --template your_base.flp, or drag beat.mid + stems/*.wav in.",
      "  Logic Pro:   Run scripts/make_logicx.py on macOS, or File -> Import -> MIDI File (beat.mid).",
      "  Ableton:     Set BPM to " + arrangement.bpm + ", drag beat.mid and stems/*.wav into Arrangement View.",
      ""
    );
    return lines.join("\n");
  }

  var api = {
    KEYS: KEYS,
    SCALES: SCALES,
    SCALE_LABELS: SCALE_LABELS,
    mulberry32: mulberry32,
    getScaleMidiNotes: getScaleMidiNotes,
    snapMidiToScale: snapMidiToScale,
    midiToName: midiToName,
    generateArrangement: generateArrangement,
    buildMidiFile: buildMidiFile,
    buildReaperProject: buildReaperProject,
    buildFlpScript: buildFlpScript,
    buildLogicScript: buildLogicScript,
    buildReadme: buildReadme
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.F76AudioMidi = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
