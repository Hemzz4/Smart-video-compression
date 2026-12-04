import React from 'react';
import { ShieldCheck, AlertTriangle, XCircle, Clock, Calculator, Layers } from 'lucide-react';
import { formatMB, formatBytesExact, formatBitrateKbps } from '../utils/format';

function MissingFieldBadge({ field }) {
  console.error(`Validation UI: Missing required metric field "${field}"`);
  return (
    <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-red-500/20 text-red-300 border border-red-500/30 text-[10px] font-mono">
      Missing: {field}
    </span>
  );
}

function CheckBadgeRow({ check }) {
  const isPass = check.status === 'passed';
  const isWarn = check.status === 'warning';
  const cls = isPass
    ? 'bg-emerald-950/30 border-emerald-500/20 text-emerald-300'
    : isWarn
      ? 'bg-amber-950/30 border-amber-500/20 text-amber-300'
      : 'bg-red-950/30 border-red-500/25 text-red-300';
  return (
    <div className={`rounded-lg border px-2.5 py-1.5 text-[11px] flex items-start justify-between gap-2 ${cls}`}>
      <div className="min-w-0">
        <p className="font-semibold truncate">{check.label || check.name}</p>
        <p className="text-[10px] text-zinc-400 break-words">{check.message}</p>
        {check.calculated && (
          <p className="text-[10px] font-mono text-zinc-300 mt-0.5 break-all">{check.calculated}</p>
        )}
      </div>
      <span className="text-[9.5px] font-bold uppercase tracking-wider shrink-0 mt-0.5">
        {check.status}
      </span>
    </div>
  );
}

function formatEvidenceLabel(value) {
  if (!value) return 'Unknown';
  return value
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function formatModeLabel(mode, fallbackUsed) {
  if (fallbackUsed || mode === 'adaptive_fallback' || mode === 'original_fallback') {
    return mode === 'original_fallback' ? 'Fixed CRF (Original Fallback)' : 'Adaptive (Single-Pass Fallback)';
  }
  if (mode === 'adaptive_jasper') return 'Adaptive (JASPER)';
  if (mode === 'fixed_crf') return 'Fixed CRF';
  return mode ? formatEvidenceLabel(mode) : 'Unknown';
}

export default function MetricsValidationCard({
  validation,
  fallbackMetrics = null,
  title = 'Validation',
  compact = false,
  dense = false,
  emptyMessage = null,
}) {
  if (!validation) {
    if (!emptyMessage) return null;
    return (
      <div className="p-3.5 rounded-xl border border-white/10 bg-zinc-950/50 text-xs text-zinc-400 flex items-center gap-2.5">
        <ShieldCheck className="w-4 h-4 text-zinc-500 shrink-0" />
        <span>{emptyMessage}</span>
      </div>
    );
  }

  const status = validation.status || 'passed';
  // Only include checks that actually executed for the current run
  const rawCalc = validation.calculated_metrics || {};
  const hasBudget = (rawCalc.budget_bytes ?? fallbackMetrics?.budget_bytes) != null;

  const QUALITY_CHECK_NAMES = new Set(['psnr_valid', 'ssim_valid', 'vmaf_valid']);
  const checks = (Array.isArray(validation.checks) ? validation.checks : []).filter(
    (c) => (c.name !== 'budget_met' || hasBudget) && c.status && c.status !== 'skipped'
  );
  const integrityChecks = checks.filter((c) => !QUALITY_CHECK_NAMES.has(c.name));
  const qualityChecks = checks.filter((c) => QUALITY_CHECK_NAMES.has(c.name));
  const integrityPassedCount = integrityChecks.filter((c) => c.status === 'passed').length;
  const qualityPassedCount = qualityChecks.filter((c) => c.status === 'passed').length;

  const metrics = {
    original_size_bytes: rawCalc.original_size_bytes ?? fallbackMetrics?.original_size_bytes ?? null,
    output_size_bytes: rawCalc.output_size_bytes ?? fallbackMetrics?.output_size_bytes ?? null,
    bytes_saved:
      rawCalc.bytes_saved ??
      (fallbackMetrics?.original_size_bytes != null && fallbackMetrics?.output_size_bytes != null
        ? fallbackMetrics.original_size_bytes - fallbackMetrics.output_size_bytes
        : null),
    size_reduction_pct:
      rawCalc.size_reduction_pct ??
      (fallbackMetrics?.original_size_bytes > 0 && fallbackMetrics?.output_size_bytes != null
        ? Number(
            (
              ((fallbackMetrics.original_size_bytes - fallbackMetrics.output_size_bytes) /
                fallbackMetrics.original_size_bytes) *
              100
            ).toFixed(2)
          )
        : null),
    compression_ratio:
      rawCalc.compression_ratio ??
      (fallbackMetrics?.original_size_bytes > 0 && fallbackMetrics?.output_size_bytes > 0
        ? Number((fallbackMetrics.original_size_bytes / fallbackMetrics.output_size_bytes).toFixed(2))
        : null),
    original_duration_s: rawCalc.original_duration_s ?? fallbackMetrics?.original_duration_s ?? null,
    output_duration_s: rawCalc.output_duration_s ?? fallbackMetrics?.output_duration_s ?? null,
    duration_delta_s:
      rawCalc.duration_delta_s ??
      (fallbackMetrics?.original_duration_s != null && fallbackMetrics?.output_duration_s != null
        ? Number(Math.abs(fallbackMetrics.original_duration_s - fallbackMetrics.output_duration_s).toFixed(3))
        : null),
    output_resolution: rawCalc.output_resolution ?? fallbackMetrics?.output_resolution ?? null,
    output_video_codec: rawCalc.output_video_codec ?? fallbackMetrics?.output_video_codec ?? null,
    original_bitrate_kbps: rawCalc.original_bitrate_kbps ?? fallbackMetrics?.original_bitrate_kbps ?? null,
    output_bitrate_kbps: rawCalc.output_bitrate_kbps ?? fallbackMetrics?.output_bitrate_kbps ?? null,
    encode_time_sec: rawCalc.encode_time_sec ?? fallbackMetrics?.encode_time_sec ?? null,
    crf_used: rawCalc.crf_used ?? fallbackMetrics?.crf_used ?? null,
    compression_mode: rawCalc.compression_mode ?? fallbackMetrics?.compression_mode ?? null,
    execution_path: rawCalc.execution_path ?? fallbackMetrics?.execution_path ?? null,
    path_verified: rawCalc.path_verified ?? fallbackMetrics?.path_verified ?? null,
    fallback_used: rawCalc.fallback_used ?? fallbackMetrics?.fallback_used ?? null,
    fallback_reason: rawCalc.fallback_reason ?? fallbackMetrics?.fallback_reason ?? null,
    psnr_db: rawCalc.psnr_db ?? fallbackMetrics?.psnr_db ?? null,
    ssim: rawCalc.ssim ?? fallbackMetrics?.ssim ?? null,
    vmaf: rawCalc.vmaf ?? fallbackMetrics?.vmaf ?? null,
    quality_threshold_passed: rawCalc.quality_threshold_passed ?? null,
    budget_bytes: rawCalc.budget_bytes ?? fallbackMetrics?.budget_bytes ?? null,
    budget_met: rawCalc.budget_met ?? fallbackMetrics?.budget_met ?? null,
    segment_allocations: rawCalc.segment_allocations ?? fallbackMetrics?.segment_allocations ?? null,
    boundary_trace: rawCalc.boundary_trace ?? null,
    path_metrics: rawCalc.path_metrics ?? null,
  };

  const passedCount = checks.filter((c) => c.status === 'passed').length;

  const metricTiles = [
    metrics.original_size_bytes != null && {
      label: 'Original (Disk)',
      value: formatMB(metrics.original_size_bytes),
      sub: formatBytesExact(metrics.original_size_bytes),
      tone: 'text-zinc-200',
    },
    metrics.output_size_bytes != null && {
      label: 'Compressed (Disk)',
      value: formatMB(metrics.output_size_bytes),
      sub: formatBytesExact(metrics.output_size_bytes),
      tone: 'text-emerald-400',
    },
    metrics.size_reduction_pct != null && {
      label: 'Calculated Reduction',
      value: `${Number(metrics.size_reduction_pct).toFixed(2)}%`,
      sub: metrics.bytes_saved != null ? `${formatMB(metrics.bytes_saved)} saved` : null,
      tone: metrics.size_reduction_pct >= 0 ? 'text-indigo-300' : 'text-amber-400',
    },
    metrics.compression_ratio != null && {
      label: 'Compression Ratio',
      value: `${Number(metrics.compression_ratio).toFixed(2)}x`,
      sub: 'Orig / Output',
      tone: 'text-purple-300',
    },
    {
      label: 'Compression Mode',
      value: formatModeLabel(metrics.compression_mode, metrics.fallback_used),
      sub: metrics.execution_path || 'Standard',
      tone: metrics.fallback_used ? 'text-amber-300' : 'text-indigo-300',
    },
    {
      label: 'CRF Used',
      value: metrics.crf_used != null
        ? (String(metrics.crf_used).toLowerCase().includes('crf') || metrics.crf_used === 'original'
          ? String(metrics.crf_used)
          : `CRF ${metrics.crf_used}`)
        : <MissingFieldBadge field="crf_used" />,
      sub: metrics.segment_allocations?.length ? `${metrics.segment_allocations.length} segments` : 'Single profile',
      tone: 'text-zinc-200',
    },
    {
      label: 'Video Bitrate',
      value: formatBitrateKbps(metrics.output_bitrate_kbps) != null
        ? `${formatBitrateKbps(metrics.output_bitrate_kbps)} kbps`
        : <MissingFieldBadge field="output_bitrate_kbps" />,
      sub: formatBitrateKbps(metrics.original_bitrate_kbps) != null
        ? `Orig: ${formatBitrateKbps(metrics.original_bitrate_kbps)} kbps`
        : <MissingFieldBadge field="original_bitrate_kbps" />,
      tone: 'text-teal-300',
    },
    {
      label: 'Encode Time',
      value: metrics.encode_time_sec != null
        ? `${Number(metrics.encode_time_sec).toFixed(2)} s`
        : <MissingFieldBadge field="encode_time_sec" />,
      sub: metrics.output_duration_s != null ? `Clip: ${Number(metrics.output_duration_s).toFixed(2)} s` : null,
      tone: metrics.encode_time_sec != null ? 'text-zinc-200' : 'text-red-300',
    },
    {
      label: 'PSNR (≥ 28 dB)',
      value: metrics.psnr_db != null
        ? `${metrics.psnr_db} dB${rawCalc.psnr_capped ? ' (capped)' : ''}`
        : <MissingFieldBadge field="psnr_db" />,
      sub: metrics.psnr_db != null ? (metrics.psnr_db >= 28 ? 'Meets threshold' : 'Below threshold') : null,
      tone: metrics.psnr_db != null ? (metrics.psnr_db >= 28 ? 'text-emerald-300' : 'text-red-300') : 'text-red-300',
    },
    {
      label: 'SSIM (≥ 0.85)',
      value: metrics.ssim != null ? `${metrics.ssim}` : <MissingFieldBadge field="ssim" />,
      sub: metrics.ssim != null ? (metrics.ssim >= 0.85 ? 'Meets threshold' : 'Below threshold') : null,
      tone: metrics.ssim != null ? (metrics.ssim >= 0.85 ? 'text-emerald-300' : 'text-red-300') : 'text-red-300',
    },
    {
      label: 'VMAF (≥ 70)',
      value: metrics.vmaf != null ? `${metrics.vmaf}` : <MissingFieldBadge field="vmaf" />,
      sub: metrics.vmaf != null ? (metrics.vmaf >= 70 ? 'Meets threshold' : 'Below threshold') : null,
      tone: metrics.vmaf != null ? (metrics.vmaf >= 70 ? 'text-emerald-300' : 'text-red-300') : 'text-red-300',
    },
    metrics.output_duration_s != null && {
      label: 'Duration Check',
      value: `${Number(metrics.output_duration_s).toFixed(2)} s`,
      sub:
        metrics.duration_delta_s != null
          ? `Δ ${Number(metrics.duration_delta_s).toFixed(3)}s`
          : metrics.original_duration_s != null
            ? `Orig ${Number(metrics.original_duration_s).toFixed(2)} s`
            : null,
      tone: 'text-zinc-200',
    },
    (metrics.output_resolution || metrics.output_video_codec) && {
      label: 'Stream & Resolution',
      value: metrics.output_resolution ? metrics.output_resolution.replace('x', '×') : metrics.output_video_codec,
      sub: metrics.output_resolution && metrics.output_video_codec ? metrics.output_video_codec : null,
      tone: 'text-teal-300',
    },
    metrics.budget_bytes != null && {
      label: 'Budget Target',
      value: formatMB(metrics.budget_bytes),
      sub: metrics.budget_met ? 'Within budget' : 'Over budget',
      tone: metrics.budget_met ? 'text-emerald-400' : 'text-amber-400',
    },
  ].filter(Boolean);

  const containerStyle =
    status === 'passed'
      ? 'bg-emerald-500/10 border-emerald-500/25'
      : status === 'warning'
        ? 'bg-amber-500/10 border-amber-500/25'
        : 'bg-red-500/10 border-red-500/25';

  const badgeStyle =
    status === 'passed'
      ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30'
      : status === 'warning'
        ? 'bg-amber-500/20 text-amber-300 border-amber-500/30'
        : 'bg-red-500/20 text-red-300 border-red-500/30';

  const StatusIcon =
    status === 'passed' ? ShieldCheck : status === 'warning' ? AlertTriangle : XCircle;

  const iconColor =
    status === 'passed'
      ? 'text-emerald-400'
      : status === 'warning'
        ? 'text-amber-400'
        : 'text-red-400';

  const validatedTime = validation.validated_at
    ? new Date(validation.validated_at).toLocaleTimeString('en-US', {
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      })
    : null;

  return (
    <div className={`rounded-2xl border text-left ${compact ? 'p-3.5 space-y-3' : dense ? 'p-3 sm:p-3.5 space-y-2.5' : 'p-4 sm:p-5 space-y-3.5'} ${containerStyle}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <StatusIcon className={`w-4 h-4 shrink-0 ${iconColor}`} />
          <span className="text-xs sm:text-sm font-bold text-white">{title}</span>
          <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider border ${badgeStyle}`}>
            {status}
          </span>
        </div>

        <div className="flex items-center gap-2 text-[11px] text-zinc-400">
          {integrityChecks.length > 0 && (
            <span className="font-mono bg-zinc-950/60 px-2 py-0.5 rounded-md border border-white/10 text-zinc-300">
              Integrity: {integrityPassedCount}/{integrityChecks.length} checks passed
            </span>
          )}
          {qualityChecks.length > 0 && (
            <span className="font-mono bg-zinc-950/60 px-2 py-0.5 rounded-md border border-white/10 text-zinc-300">
              Quality: {qualityPassedCount}/{qualityChecks.length} checks passed
            </span>
          )}
          {validatedTime && (
            <span className="hidden sm:inline-flex items-center gap-1 text-zinc-500">
              <Clock className="w-3 h-3" />
              {validatedTime}
            </span>
          )}
        </div>
      </div>

      {validation.summary && (
        <p className="text-xs text-zinc-300 leading-relaxed">{validation.summary}</p>
      )}

      {metricTiles.length > 0 && (
        <div className={`rounded-xl bg-zinc-950/70 border border-white/10 ${dense ? 'p-2.5 space-y-1.5' : 'p-3 space-y-2.5'}`}>
          <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-zinc-400">
            <Calculator className="w-3.5 h-3.5 text-indigo-400" />
            <span>Calculated Metrics (SI MB = 10⁶ B, Verified from Files &amp; FFprobe)</span>
          </div>
          <div className={`grid ${compact ? 'grid-cols-2 gap-2' : dense ? 'grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-1.5' : 'grid-cols-2 sm:grid-cols-4 gap-2'}`}>
            {metricTiles.map((tile) => (
              <div key={tile.label} className={`rounded-lg bg-zinc-900/80 border border-white/5 min-w-0 ${dense ? 'px-2 py-1.5' : 'px-2.5 py-2'}`}>
                <p className="text-[9.5px] uppercase tracking-wider text-zinc-500 font-semibold truncate">
                  {tile.label}
                </p>
                <div className={`${dense ? 'text-xs' : 'text-xs sm:text-sm'} font-mono font-bold mt-0.5 truncate ${tile.tone}`}>
                  {tile.value}
                </div>
                {tile.sub && (
                  <p className="text-[9.5px] font-mono text-zinc-400 truncate mt-0.5">{tile.sub}</p>
                )}
              </div>
            ))}
          </div>

          {/* Dedicated Path & Budget Verification Rows */}
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-1.5 pt-1 border-t border-white/5 text-[10.5px] font-mono">
            <div className="rounded bg-zinc-900/70 px-2 py-1 border border-white/5">
              <span className="block text-[9px] uppercase text-zinc-500">path_verified</span>
              <span className={metrics.path_verified ? 'text-emerald-300 font-bold' : 'text-red-300 font-bold'}>
                {metrics.path_verified != null ? String(Boolean(metrics.path_verified)) : <MissingFieldBadge field="path_verified" />}
              </span>
            </div>
            <div className="rounded bg-zinc-900/70 px-2 py-1 border border-white/5">
              <span className="block text-[9px] uppercase text-zinc-500">Frames (Comp / Orig)</span>
              <span className="text-zinc-200 font-bold">
                {metrics.path_metrics?.output_frames != null && metrics.path_metrics?.original_frames != null
                  ? `${metrics.path_metrics.output_frames}/${metrics.path_metrics.original_frames}`
                  : <MissingFieldBadge field="frame_counts" />}
              </span>
            </div>
            <div className="rounded bg-zinc-900/70 px-2 py-1 border border-white/5">
              <span className="block text-[9px] uppercase text-zinc-500">PTS Offset</span>
              <span className="text-zinc-200 font-bold">
                {metrics.path_metrics?.pts_offset_s != null
                  ? `${Number(metrics.path_metrics.pts_offset_s).toFixed(3)} s`
                  : <MissingFieldBadge field="pts_offset_s" />}
              </span>
            </div>
            <div className="rounded bg-zinc-900/70 px-2 py-1 border border-white/5">
              <span className="block text-[9px] uppercase text-zinc-500">PTS Drift</span>
              <span className="text-zinc-200 font-bold">
                {metrics.path_metrics?.pts_drift_s != null
                  ? `${Number(metrics.path_metrics.pts_drift_s).toFixed(3)} s`
                  : <MissingFieldBadge field="pts_drift_s" />}
              </span>
            </div>
            <div className="rounded bg-zinc-900/70 px-2 py-1 border border-white/5">
              <span className="block text-[9px] uppercase text-zinc-500">Budget Bytes</span>
              <span className="text-zinc-200 font-bold">
                {metrics.budget_bytes != null
                  ? formatBytesExact(metrics.budget_bytes)
                  : <MissingFieldBadge field="budget_bytes" />}
              </span>
            </div>
            <div className="rounded bg-zinc-900/70 px-2 py-1 border border-white/5">
              <span className="block text-[9px] uppercase text-zinc-500">Measured Bytes</span>
              <span className="text-emerald-300 font-bold">
                {metrics.output_size_bytes != null
                  ? formatBytesExact(metrics.output_size_bytes)
                  : <MissingFieldBadge field="output_size_bytes" />}
              </span>
            </div>
            <div className="rounded bg-zinc-900/70 px-2 py-1 border border-white/5">
              <span className="block text-[9px] uppercase text-zinc-500">budget_met</span>
              <span className={metrics.budget_met ? 'text-emerald-300 font-bold' : 'text-red-300 font-bold'}>
                {metrics.budget_met != null ? String(Boolean(metrics.budget_met)) : <MissingFieldBadge field="budget_met" />}
              </span>
            </div>
          </div>
        </div>
      )}

      {/* Split Sub-Blocks: Integrity checks and Quality checks */}
      {(integrityChecks.length > 0 || qualityChecks.length > 0) && (
        <div className="space-y-2.5">
          {integrityChecks.length > 0 && (
            <div className="rounded-xl bg-zinc-950/70 border border-white/10 p-3 space-y-2">
              <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-zinc-400">
                <span>Integrity checks</span>
                <span className="font-mono text-zinc-300">{integrityPassedCount}/{integrityChecks.length} checks passed</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-1.5">
                {integrityChecks.map((check) => (
                  <CheckBadgeRow key={check.name} check={check} />
                ))}
              </div>
            </div>
          )}

          {qualityChecks.length > 0 && (
            <div className="rounded-xl bg-zinc-950/70 border border-white/10 p-3 space-y-2">
              <div className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-zinc-400">
                <span>Quality checks</span>
                <span className="font-mono text-zinc-300">{qualityPassedCount}/{qualityChecks.length} checks passed</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-1.5">
                {qualityChecks.map((check) => (
                  <CheckBadgeRow key={check.name} check={check} />
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Per-segment CRF and Token allocation breakdown */}
      {metrics.segment_allocations && metrics.segment_allocations.length > 0 && (
        <div className="rounded-xl bg-zinc-950/70 border border-white/10 p-3 space-y-2">
          <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-zinc-400">
            <Layers className="w-3.5 h-3.5 text-purple-400" />
            <span>Per-Segment Allocation (CRF &amp; Context Tokens)</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {metrics.segment_allocations.map((seg, idx) => (
              <div key={seg.segment_id ?? idx} className="rounded-lg bg-zinc-900/80 border border-white/5 px-2.5 py-1.5 text-[11px] font-mono">
                <div className="flex items-center justify-between text-zinc-300 font-semibold">
                  <span>Seg #{seg.segment_id ?? idx + 1}</span>
                  <span className="text-indigo-300">CRF {seg.q_i}</span>
                </div>
                <div className="flex items-center justify-between text-[10px] text-zinc-400 mt-0.5">
                  <span>{seg.z_i ?? 0} tok</span>
                  <span className="truncate max-w-[80px]">{seg.tier || 'fixed'}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {validation.errors?.length > 0 && (
        <div className="rounded-xl bg-red-950/40 border border-red-500/30 p-2.5 text-[11px] text-red-300 space-y-1">
          {validation.errors.map((err, idx) => (
            <div key={idx} className="flex items-start gap-1.5">
              <XCircle className="w-3.5 h-3.5 text-red-400 shrink-0 mt-0.5" />
              <span>{err}</span>
            </div>
          ))}
        </div>
      )}

      {validation.warnings?.length > 0 && (
        <div className="rounded-xl bg-amber-950/40 border border-amber-500/30 p-2.5 text-[11px] text-amber-300 space-y-1">
          {validation.warnings.map((warn, idx) => (
            <div key={idx} className="flex items-start gap-1.5">
              <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
              <span>{warn}</span>
            </div>
          ))}
        </div>
      )}

      {validation.baseline_validation && (
        <div className="pt-2 border-t border-white/10 flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
          <span className="font-semibold text-zinc-300">Baseline Evidence:</span>
          <span className="px-2 py-0.5 rounded bg-zinc-950/60 border border-white/10">
            Standard FFmpeg: <strong className="text-zinc-200">{formatEvidenceLabel(validation.baseline_validation.standard_ffmpeg)}</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-zinc-950/60 border border-white/10">
            Ordinary Summary: <strong className="text-zinc-200">{formatEvidenceLabel(validation.baseline_validation.ordinary_summary)}</strong>
          </span>
          <span className="px-2 py-0.5 rounded bg-zinc-950/60 border border-white/10">
            Smart AI: <strong className="text-emerald-300">{formatEvidenceLabel(validation.baseline_validation.smart_ai)}</strong>
          </span>
        </div>
      )}

      {validation.benchmark_note && (
        <p className="text-[11px] text-zinc-400 italic">{validation.benchmark_note}</p>
      )}
    </div>
  );
}
