(function () {
  "use strict";

  var CRC_TABLE = new Uint32Array(256);
  for (var i = 0; i < 256; i++) {
    var c = i;
    for (var j = 0; j < 8; j++) {
      c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    }
    CRC_TABLE[i] = c >>> 0;
  }

  function crc32(bytes) {
    var c = 0xffffffff;
    for (var i = 0; i < bytes.length; i++) {
      c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    }
    return (c ^ 0xffffffff) >>> 0;
  }

  function toUtf8(input) {
    if (input instanceof Uint8Array) {
      return input;
    }
    return new TextEncoder().encode(String(input));
  }

  function writeU16(view, offset, val) {
    view.setUint16(offset, val & 0xffff, true);
  }

  function writeU32(view, offset, val) {
    view.setUint32(offset, val >>> 0, true);
  }

  function dosTimestamp(date) {
    var d = date || new Date();
    var year = Math.max(1980, d.getFullYear());
    var dosDate = ((year - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate();
    var dosTime = (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1);
    return { dosDate: dosDate & 0xffff, dosTime: dosTime & 0xffff };
  }

  function buildZip(entries) {
    var now = dosTimestamp(new Date());
    var localParts = [];
    var centralParts = [];
    var offset = 0;

    for (var i = 0; i < entries.length; i++) {
      var nameBytes = toUtf8(entries[i].name);
      var dataBytes = toUtf8(entries[i].data);
      var crc = crc32(dataBytes);
      var size = dataBytes.length;

      var localHeader = new Uint8Array(30 + nameBytes.length);
      var lv = new DataView(localHeader.buffer);
      writeU32(lv, 0, 0x04034b50);
      writeU16(lv, 4, 20);
      writeU16(lv, 6, 0x0800);
      writeU16(lv, 8, 0);
      writeU16(lv, 10, now.dosTime);
      writeU16(lv, 12, now.dosDate);
      writeU32(lv, 14, crc);
      writeU32(lv, 18, size);
      writeU32(lv, 22, size);
      writeU16(lv, 26, nameBytes.length);
      writeU16(lv, 28, 0);
      localHeader.set(nameBytes, 30);

      localParts.push(localHeader);
      localParts.push(dataBytes);

      var centralHeader = new Uint8Array(46 + nameBytes.length);
      var cv = new DataView(centralHeader.buffer);
      writeU32(cv, 0, 0x02014b50);
      writeU16(cv, 4, 20);
      writeU16(cv, 6, 20);
      writeU16(cv, 8, 0x0800);
      writeU16(cv, 10, 0);
      writeU16(cv, 12, now.dosTime);
      writeU16(cv, 14, now.dosDate);
      writeU32(cv, 16, crc);
      writeU32(cv, 20, size);
      writeU32(cv, 24, size);
      writeU16(cv, 28, nameBytes.length);
      writeU16(cv, 30, 0);
      writeU16(cv, 32, 0);
      writeU16(cv, 34, 0);
      writeU16(cv, 36, 0);
      writeU32(cv, 38, 0);
      writeU32(cv, 42, offset);
      centralHeader.set(nameBytes, 46);

      centralParts.push(centralHeader);
      offset += localHeader.length + dataBytes.length;
    }

    var centralSize = 0;
    for (var j = 0; j < centralParts.length; j++) {
      centralSize += centralParts[j].length;
    }

    var eocd = new Uint8Array(22);
    var ev = new DataView(eocd.buffer);
    writeU32(ev, 0, 0x06054b50);
    writeU16(ev, 4, 0);
    writeU16(ev, 6, 0);
    writeU16(ev, 8, entries.length);
    writeU16(ev, 10, entries.length);
    writeU32(ev, 12, centralSize);
    writeU32(ev, 16, offset);
    writeU16(ev, 20, 0);

    var totalSize = offset + centralSize + eocd.length;
    var out = new Uint8Array(totalSize);
    var cursor = 0;
    for (var k = 0; k < localParts.length; k++) {
      out.set(localParts[k], cursor);
      cursor += localParts[k].length;
    }
    for (var m = 0; m < centralParts.length; m++) {
      out.set(centralParts[m], cursor);
      cursor += centralParts[m].length;
    }
    out.set(eocd, cursor);
    return out;
  }

  function writeAscii(view, offset, str) {
    for (var i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  }

  function encodeWav(audioBuffer) {
    var numChannels = Math.min(2, audioBuffer.numberOfChannels);
    var sampleRate = audioBuffer.sampleRate;
    var numFrames = audioBuffer.length;
    var bytesPerSample = 2;
    var blockAlign = numChannels * bytesPerSample;
    var dataSize = numFrames * blockAlign;
    var buffer = new ArrayBuffer(44 + dataSize);
    var view = new DataView(buffer);

    writeAscii(view, 0, "RIFF");
    writeU32(view, 4, 36 + dataSize);
    writeAscii(view, 8, "WAVE");
    writeAscii(view, 12, "fmt ");
    writeU32(view, 16, 16);
    writeU16(view, 20, 1);
    writeU16(view, 22, numChannels);
    writeU32(view, 24, sampleRate);
    writeU32(view, 28, sampleRate * blockAlign);
    writeU16(view, 32, blockAlign);
    writeU16(view, 34, 16);
    writeAscii(view, 36, "data");
    writeU32(view, 40, dataSize);

    var channels = [];
    for (var c = 0; c < numChannels; c++) {
      channels.push(audioBuffer.getChannelData(c));
    }

    var offset = 44;
    for (var i = 0; i < numFrames; i++) {
      for (var ch = 0; ch < numChannels; ch++) {
        var sample = channels[ch][i];
        if (sample > 1) sample = 1;
        else if (sample < -1) sample = -1;
        var int16 = sample < 0 ? Math.round(sample * 32768) : Math.round(sample * 32767);
        view.setInt16(offset, int16, true);
        offset += 2;
      }
    }
    return new Uint8Array(buffer);
  }

  window.F76AudioZip = {
    crc32: crc32,
    buildZip: buildZip,
    encodeWav: encodeWav
  };
})();
