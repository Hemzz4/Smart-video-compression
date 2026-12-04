/**
 * Format bytes consistently using decimal SI units (1 MB = 1,000,000 bytes)
 * and Western thousands grouping (en-US).
 */
export function formatSize(bytes) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes)) || Number(bytes) <= 0) {
    return '0 B';
  }
  const num = Number(bytes);
  const k = 1000;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.min(sizes.length - 1, Math.floor(Math.log(num) / Math.log(k)));
  return `${parseFloat((num / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
}

export function formatMB(bytes) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes)) || Number(bytes) <= 0) {
    return '0.00 MB';
  }
  return `${(Number(bytes) / 1_000_000).toFixed(2)} MB`;
}

export function formatBytesExact(bytes) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes))) {
    return null;
  }
  return `${Number(bytes).toLocaleString('en-US')} B`;
}

export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || Number(seconds) < 0) return '0.00 s';
  return `${Number(seconds).toFixed(2)} s`;
}

export function formatBitrateKbps(kbps) {
  if (kbps === null || kbps === undefined || Number.isNaN(Number(kbps))) {
    return null;
  }
  return Number(kbps).toFixed(1);
}

export function computeBitrateKbps(bytes, durationSec) {
  if (bytes === null || bytes === undefined || durationSec === null || durationSec === undefined) {
    return null;
  }
  const b = Number(bytes);
  const d = Number(durationSec);
  if (Number.isNaN(b) || Number.isNaN(d) || d <= 0) return null;
  return Number(((b * 8) / (d * 1000)).toFixed(1));
}

export function isLectureTopicsVisible(metadata) {
  if (!metadata) return false;
  if (metadata.is_lecture_content === false) return false;
  const topics = metadata.topics || [];
  if (topics.length === 0) return false;
  const hasAudio = Boolean(metadata.audio_codec && metadata.audio_codec !== 'none');
  const ctxCat = String(metadata.context_compression?.category || '').toLowerCase();
  const nonLectureCategories = ['gaming', 'game', 'sports', 'action', 'music', 'high motion', 'high_motion'];
  if (nonLectureCategories.some((c) => ctxCat.includes(c))) {
    return false;
  }
  const isGenericFallback =
    topics.length === 1 &&
    (topics[0].is_fallback || topics[0].title === 'Complete Topic / Lecture Walkthrough');
  if (isGenericFallback && !hasAudio && !ctxCat) {
    return false;
  }
  return true;
}
