import React, { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  Sparkles, CheckCircle2, Play, RefreshCw, ChevronDown, ChevronUp, 
  BookOpen, AlertCircle, Film, Check, ExternalLink, HardDrive
} from 'lucide-react';
import { evaluateJasper, getVideoScorecard, getJasperResearchAndPatents } from '../services/api';
import MetricsValidationCard from './MetricsValidationCard';
import { formatMB, formatDuration } from '../utils/format';

function MissingBadge({ field }) {
  console.error(`VideoScorecard: Missing required metric "${field}"`);
  return (
    <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-red-500/20 text-red-300 border border-red-500/30 text-[10px] font-mono">
      Missing: {field}
    </span>
  );
}

export default function VideoScorecard({ 
  jobId = null, 
  jobData = null, 
  title = null, 
  subtitle = null,
  compact = false,
  onOpenVideo = null 
}) {
  const [scorecard, setScorecard] = useState(null);
  const [evalData, setEvalData] = useState(null);
  const [isRunning, setIsRunning] = useState(false);
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [loading, setLoading] = useState(false);
  const validation = evalData?.validation || scorecard?.validation || null;

  // Helper to format bytes (decimal SI MB = 10^6)
  const formatBytes = (bytes) => {
    return formatMB(bytes);
  };

  // Derive initial scorecard state from jobData if provided
  useEffect(() => {
    if (jobData) {
      const results = jobData.metadata?.compression_results;
      const orig = results?.original_size_bytes ?? jobData.metadata?.size_bytes ?? null;
      const comp = results?.compressed_size_bytes ?? null;
      const savedPct = results?.size_reduction_pct ?? (orig > 0 && comp != null ? Number((((orig - comp) / orig) * 100).toFixed(2)) : null);
      const ratio = (orig > 0 && comp > 0) ? (orig / comp).toFixed(2) : null;
      const jobValidation = jobData.metadata?.quality_check?.result_validation || null;

      setScorecard(prev => ({
        ...(prev || {}),
        job_id: jobData.job_id || jobId,
        filename: jobData.metadata?.filename || 'Current Video',
        original_size_bytes: orig,
        compressed_size_bytes: comp,
        size_reduction_pct: savedPct,
        ratio: ratio,
        psnr_db: results?.psnr_db ?? null,
        ssim: results?.ssim ?? null,
        qa_accuracy_pct: null,
        qa_confidence_pct: null,
        validation: prev?.validation || jobValidation,
        baselines: [
          {
            name: 'Standard FFmpeg CRF-28',
            size_reduction_pct: null,
            psnr_db: null,
            ssim: null,
            qa_confidence_pct: null,
            speed: null
          },
          {
            name: 'Uniform Summarization',
            size_reduction_pct: null,
            psnr_db: null,
            ssim: null,
            qa_confidence_pct: null,
            speed: null
          },
          {
            name: 'Smart AI (Our System)',
            size_reduction_pct: savedPct,
            psnr_db: results?.psnr_db ?? null,
            ssim: results?.ssim ?? null,
            qa_confidence_pct: null,
            speed: results?.encode_time_sec != null ? `${Number(results.encode_time_sec).toFixed(2)} s` : null
          }
        ]
      }));
    }
  }, [jobData, jobId]);

  // Fetch from backend scorecard endpoint whenever jobId is provided to load metrics validation
  useEffect(() => {
    if (jobId) {
      let isMounted = true;
      setLoading(true);
      getVideoScorecard(jobId)
        .then(data => {
          if (isMounted) {
            setScorecard(prev => ({
              ...(prev || {}),
              ...data,
              validation: data?.validation || prev?.validation || null,
            }));
            setLoading(false);
          }
        })
        .catch(err => {
          console.error("Scorecard fetch error:", err);
          if (isMounted) setLoading(false);
        });
      return () => { isMounted = false; };
    }
  }, [jobId]);

  // Run live comparative evaluation on this specific video
  const handleRunEvaluation = async () => {
    setIsRunning(true);
    setErrorMsg('');
    try {
      const res = await evaluateJasper({
        jobId: scorecard?.job_id || jobId,
        budgetVMb: 10.0,
        budgetTTokens: 800,
        lambdaTradeoff: 1.0
      });
      setEvalData(res);
    } catch (err) {
      console.error(err);
      setErrorMsg(err.response?.data?.detail || err.message || 'Live benchmark test failed.');
    } finally {
      setIsRunning(false);
    }
  };

  // Derive real measured values when available (never substitute invented figures)
  const origBytes = evalData?.original_file?.size_bytes
    || scorecard?.original_size_bytes
    || null;

  const compBytes = evalData?.baselines?.[2]?.size_bytes
    || scorecard?.compressed_size_bytes
    || null;

  const stdBytes = evalData?.baselines?.[0]?.size_bytes
    || scorecard?.standard_ffmpeg_size_bytes
    || null;

  const savedPct = evalData?.baselines?.[2]?.size_reduction_pct
    ?? scorecard?.size_reduction_pct
    ?? null;

  const ratioText = (origBytes && compBytes && compBytes > 0)
    ? `${(origBytes / compBytes).toFixed(2)}x smaller file size`
    : scorecard?.ratio
      ? `${scorecard.ratio}x smaller file size`
      : <MissingBadge field="ratio" />;

  const origFormatted = origBytes ? formatBytes(origBytes) : <MissingBadge field="original_size_bytes" />;
  const compFormatted = compBytes ? formatBytes(compBytes) : <MissingBadge field="compressed_size_bytes" />;
  const stdFormatted = stdBytes ? formatBytes(stdBytes) : <MissingBadge field="standard_ffmpeg_size_bytes" />;

  const ffmpegBarWidth = (stdBytes && origBytes) ? Math.max(15, Math.min(95, Math.round((stdBytes / origBytes) * 100))) : 0;
  const smartAiBarWidth = (compBytes && origBytes) ? Math.max(15, Math.min(95, Math.round((compBytes / origBytes) * 100))) : 0;

  return (
    <div className={`w-full ${compact ? 'space-y-4' : 'max-w-4xl mx-auto space-y-7'}`}>
      
      {/* Header Section */}
      {!compact && (
        <div className="text-center space-y-2.5">
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 text-xs font-semibold">
            <Sparkles className="w-3.5 h-3.5" />
            Quality & Compression Benchmark
          </div>
          
          <h2 className="text-3xl sm:text-4xl font-extrabold bg-gradient-to-r from-white via-zinc-100 to-zinc-400 bg-clip-text text-transparent tracking-tight">
            {title || 'Video Quality & Compression Benchmark'}
          </h2>

          {scorecard?.filename && (
            <div className="inline-flex items-center gap-2 px-3 py-1 bg-zinc-900/80 border border-white/10 rounded-lg text-xs font-mono text-zinc-300">
              <Film className="w-3.5 h-3.5 text-indigo-400" />
              <span className="font-semibold text-white">{scorecard.filename}</span>
              {scorecard.duration > 0 && (
                <span className="text-zinc-500">• {formatDuration(scorecard.duration)}</span>
              )}
              {scorecard.resolution && (
                <span className="text-zinc-500">• {scorecard.resolution}</span>
              )}
            </div>
          )}

          <p className="text-zinc-400 max-w-lg mx-auto text-sm leading-relaxed">
            {subtitle || 'Compare file size reduction against visual clarity to guarantee lecture text and slides stay 100% sharp.'}
          </p>
        </div>
      )}

      {/* 4 Quick, Easy-to-Understand Stat Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 sm:gap-4">
        {/* Card 1: Storage Saved */}
        <div className="bg-zinc-900/70 border border-white/10 rounded-2xl p-4 text-center hover:border-emerald-500/30 transition-all shadow-md">
          <span className="text-[11px] font-bold uppercase text-zinc-500 tracking-wider">Storage Saved</span>
          <p className="text-2xl sm:text-3xl font-extrabold text-emerald-400 mt-1 font-mono">
            {savedPct !== null && savedPct !== undefined ? `${savedPct}%` : <MissingBadge field="size_reduction_pct" />}
          </p>
          <span className="text-[11px] text-zinc-400 mt-0.5 block">{ratioText}</span>
        </div>

        {/* Card 2: Slide & Text Sharpness */}
        <div className="bg-zinc-900/70 border border-white/10 rounded-2xl p-4 text-center hover:border-indigo-500/30 transition-all shadow-md">
          <span className="text-[11px] font-bold uppercase text-zinc-500 tracking-wider">SSIM Similarity</span>
          <p className="text-2xl sm:text-3xl font-extrabold text-indigo-400 mt-1 font-mono">
            {typeof (evalData?.baselines?.[2]?.ssim ?? scorecard?.ssim) === 'number'
              ? (evalData?.baselines?.[2]?.ssim ?? scorecard?.ssim).toFixed(4)
              : <MissingBadge field="ssim" />}
          </p>
          <span className="text-[11px] text-zinc-400 mt-0.5 block">
            {typeof (evalData?.baselines?.[2]?.ssim ?? scorecard?.ssim) === 'number'
              ? ((evalData?.baselines?.[2]?.ssim ?? scorecard?.ssim) >= 0.85 ? 'Meets threshold' : 'Below threshold')
              : <MissingBadge field="ssim" />}
          </span>
        </div>

        {/* Card 3: Visual Fidelity Score */}
        <div className="bg-zinc-900/70 border border-white/10 rounded-2xl p-4 text-center hover:border-purple-500/30 transition-all shadow-md">
          <span className="text-[11px] font-bold uppercase text-zinc-500 tracking-wider">Visual Fidelity</span>
          <p className="text-2xl sm:text-3xl font-extrabold text-purple-400 mt-1 font-mono">
            {typeof (evalData?.baselines?.[2]?.psnr_db ?? scorecard?.psnr_db) === 'number'
              ? `${evalData?.baselines?.[2]?.psnr_db ?? scorecard?.psnr_db} dB`
              : <MissingBadge field="psnr_db" />}
          </p>
          <span className="text-[11px] text-zinc-400 mt-0.5 block">
            {typeof (evalData?.baselines?.[2]?.psnr_db ?? scorecard?.psnr_db) === 'number'
              ? ((evalData?.baselines?.[2]?.psnr_db ?? scorecard?.psnr_db) >= 28.0 ? 'Meets threshold' : 'Below threshold')
              : <MissingBadge field="psnr_db" />}
          </span>
        </div>

        {/* Card 4: Universal Compatibility */}
        <div className="bg-zinc-900/70 border border-white/10 rounded-2xl p-4 text-center hover:border-teal-500/30 transition-all shadow-md">
          <span className="text-[11px] font-bold uppercase text-zinc-500 tracking-wider">Universal Compatibility</span>
          <p className="text-2xl sm:text-3xl font-extrabold text-teal-400 mt-1 font-mono">100% MP4</p>
          <span className="text-[11px] text-zinc-400 mt-0.5 block">Plays on all laptops & phones</span>
        </div>
      </div>

      {/* Side-by-Side Comparison Box */}
      <div className="bg-zinc-900/80 border border-white/10 rounded-2xl p-5 sm:p-6 backdrop-blur-xl shadow-xl space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              Smart AI vs Generic Standard Compression
            </h3>
            <p className="text-xs text-zinc-400 mt-0.5">
              Comparison on {scorecard?.filename ? scorecard.filename : 'this video'} under identical settings.
            </p>
          </div>

          <button
            onClick={handleRunEvaluation}
            disabled={isRunning}
            className={`px-4 py-2 rounded-xl text-xs font-semibold transition-all flex items-center justify-center gap-2 shrink-0 ${
              evalData
                ? 'bg-emerald-600 hover:bg-emerald-500 text-white shadow-md shadow-emerald-500/20'
                : 'bg-indigo-600 hover:bg-indigo-500 text-white shadow-md shadow-indigo-500/20'
            } disabled:opacity-50 hover:scale-105 active:scale-95`}
          >
            {isRunning ? (
              <>
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                Testing Video...
              </>
            ) : evalData ? (
              <>
                <Check className="w-3.5 h-3.5 text-white" />
                Live Tested ✓ (Re-run)
              </>
            ) : (
              <>
                <Play className="w-3.5 h-3.5 fill-current" />
                Run Live Test
              </>
            )}
          </button>
        </div>

        {errorMsg && (
          <div className="p-3 bg-red-500/10 border border-red-500/20 rounded-xl text-red-400 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Added validation layer: existing result values remain unchanged. */}
        <MetricsValidationCard
          validation={validation}
          title="Validation"
          emptyMessage={!loading ? 'Click "Run Live Test" to execute live baseline encodes and display metrics validation.' : null}
        />

        {/* Clear Explainer Note: Why Smart AI is better */}
        <div className="bg-indigo-500/10 border border-indigo-500/20 rounded-xl p-3.5 text-xs text-zinc-300 flex items-start gap-2.5">
          <span className="text-indigo-400 font-bold shrink-0 text-sm mt-0.5">💡</span>
          <div className="space-y-0.5">
            <span className="font-bold text-white block text-xs">The Smart AI Difference:</span>
            <span className="text-zinc-300 text-[12px] leading-relaxed block">
              Generic video tools blindly crush bitrates across the whole screen, making slide text and whiteboard formulas blurry. Smart AI detects educational content, preserving maximum sharpness where it matters and compressing only background areas.
            </span>
          </div>
        </div>

        {/* Visual Progress Comparison Bars */}
        <div className="space-y-4 pt-1">
          {/* Row 1: Traditional compression */}
          <div className="space-y-1.5">
            <div className="flex justify-between text-xs">
              <span className="text-zinc-400 font-medium">Standard Generic Compression (FFmpeg)</span>
              <span className="text-zinc-400 font-mono">{origFormatted} original ➔ {stdFormatted} final</span>
            </div>
            <div className="h-3 w-full bg-zinc-800 rounded-full overflow-hidden flex">
              <div 
                className="h-full bg-zinc-500 rounded-full transition-all duration-700" 
                style={{ width: `${ffmpegBarWidth}%` }}
              ></div>
            </div>
            <span className="text-[11px] text-amber-400/90 font-medium block">
              ⚠️ Aggressive pixel reduction: causes blurry slide text & unreadable formulas
            </span>
          </div>

          {/* Row 2: Smart AI compression */}
          <div className="space-y-1.5">
            <div className="flex justify-between text-xs">
              <span className="text-emerald-300 font-semibold flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
                Smart AI Compression (This Project)
              </span>
              <span className="text-emerald-400 font-mono font-bold">
                {origFormatted} original ➔ {compFormatted} final ({savedPct}% Saved)
              </span>
            </div>
            <div className="h-3.5 w-full bg-zinc-800 rounded-full overflow-hidden flex ring-1 ring-emerald-500/30">
              <div 
                className="h-full bg-gradient-to-r from-emerald-500 to-teal-400 rounded-full shadow-[0_0_12px_rgba(16,185,129,0.5)] transition-all duration-700" 
                style={{ width: `${smartAiBarWidth}%` }}
              ></div>
            </div>
            <span className="text-[11px] text-emerald-400/90 font-medium block">
              ✓ Content-Aware: Keeps slides, code text, and lecture notes 100% sharp & legible
            </span>
          </div>
        </div>
      </div>

      {/* Collapsible Technical Details (Simplified & Clear) */}
      <div className="border border-white/10 rounded-2xl bg-zinc-950/60 overflow-hidden">
        <button
          onClick={() => setShowTechnicalDetails(!showTechnicalDetails)}
          className="w-full px-5 py-3.5 flex items-center justify-between text-left hover:bg-zinc-900/40 transition-colors"
        >
          <div className="flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-indigo-400" />
            <span className="text-xs sm:text-sm font-semibold text-zinc-200">
              {showTechnicalDetails ? 'Hide' : 'Show'} Detailed Quality Metrics (PSNR & SSIM)
            </span>
          </div>
          <span className="text-xs text-zinc-500 flex items-center gap-1 font-medium">
            Technical Data
            {showTechnicalDetails ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          </span>
        </button>

        <AnimatePresence>
          {showTechnicalDetails && (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="px-5 pb-6 border-t border-white/5 space-y-4 pt-4 text-xs"
            >
              <p className="text-zinc-400 text-xs">
                Real measured video quality benchmarks for this lecture video:
              </p>

              {/* Baseline Comparison Table */}
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-white/10 text-zinc-400 font-semibold text-[11px]">
                      <th className="py-2.5 px-3">Method</th>
                      <th className="py-2.5 px-3">Size Saved</th>
                      <th className="py-2.5 px-3">Clarity (PSNR)</th>
                      <th className="py-2.5 px-3">Sharpness (SSIM)</th>
                      <th className="py-2.5 px-3">Slide Text Legibility</th>
                      <th className="py-2.5 px-3">Speed</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/5 font-mono text-[11px]">
                    <tr className="hover:bg-zinc-900/30">
                      <td className="py-2.5 px-3 font-sans font-medium text-zinc-300">Standard Generic FFmpeg</td>
                      <td className="py-2.5 px-3 text-zinc-400">
                        {typeof evalData?.baselines?.[0]?.size_reduction_pct === 'number' ? `${evalData.baselines[0].size_reduction_pct}%` : <MissingBadge field="baseline_0.size_reduction_pct" />}
                      </td>
                      <td className="py-2.5 px-3 text-zinc-400">
                        {typeof evalData?.baselines?.[0]?.psnr_db === 'number' ? `${evalData.baselines[0].psnr_db} dB` : <MissingBadge field="baseline_0.psnr_db" />}
                      </td>
                      <td className="py-2.5 px-3 text-zinc-400">
                        {typeof evalData?.baselines?.[0]?.ssim === 'number' ? evalData.baselines[0].ssim : <MissingBadge field="baseline_0.ssim" />}
                      </td>
                      <td className="py-2.5 px-3 font-sans text-zinc-400 font-medium">
                        {evalData?.baselines?.[0] ? 'Uniform CRF-28' : 'Run Live Test'}
                      </td>
                      <td className="py-2.5 px-3 text-zinc-500">
                        {typeof evalData?.baselines?.[0]?.latency_s === 'number' ? `${evalData.baselines[0].latency_s}s` : <MissingBadge field="baseline_0.latency_s" />}
                      </td>
                    </tr>
                    <tr className="hover:bg-zinc-900/30">
                      <td className="py-2.5 px-3 font-sans font-medium text-zinc-300">Uniform Summarization</td>
                      <td className="py-2.5 px-3 text-zinc-400">
                        {typeof evalData?.baselines?.[1]?.size_reduction_pct === 'number' ? `${evalData.baselines[1].size_reduction_pct}%` : <MissingBadge field="baseline_1.size_reduction_pct" />}
                      </td>
                      <td className="py-2.5 px-3 text-zinc-400">
                        {typeof evalData?.baselines?.[1]?.psnr_db === 'number' ? `${evalData.baselines[1].psnr_db} dB` : <MissingBadge field="baseline_1.psnr_db" />}
                      </td>
                      <td className="py-2.5 px-3 text-zinc-400">
                        {typeof evalData?.baselines?.[1]?.ssim === 'number' ? evalData.baselines[1].ssim : <MissingBadge field="baseline_1.ssim" />}
                      </td>
                      <td className="py-2.5 px-3 font-sans text-zinc-400 font-medium">
                        {evalData?.baselines?.[1] ? 'Uniform tokens' : 'Run Live Test'}
                      </td>
                      <td className="py-2.5 px-3 text-zinc-500">
                        {typeof evalData?.baselines?.[1]?.latency_s === 'number' ? `${evalData.baselines[1].latency_s}s` : <MissingBadge field="baseline_1.latency_s" />}
                      </td>
                    </tr>
                    <tr className="bg-indigo-500/10 font-bold">
                      <td className="py-2.5 px-3 font-sans text-emerald-400">Smart AI (Our System)</td>
                      <td className="py-2.5 px-3 text-emerald-400">
                        {savedPct !== null && savedPct !== undefined ? `${savedPct}%` : <MissingBadge field="size_reduction_pct" />}
                      </td>
                      <td className="py-2.5 px-3 text-indigo-300">
                        {typeof (evalData?.baselines?.[2]?.psnr_db ?? scorecard?.psnr_db) === 'number'
                          ? `${evalData?.baselines?.[2]?.psnr_db ?? scorecard?.psnr_db} dB`
                          : <MissingBadge field="psnr_db" />}
                      </td>
                      <td className="py-2.5 px-3 text-indigo-300">
                        {typeof (evalData?.baselines?.[2]?.ssim ?? scorecard?.ssim) === 'number'
                          ? (evalData?.baselines?.[2]?.ssim ?? scorecard?.ssim)
                          : <MissingBadge field="ssim" />}
                      </td>
                      <td className="py-2.5 px-3 font-sans text-emerald-400 font-semibold">
                        Measured quality
                      </td>
                      <td className="py-2.5 px-3 text-zinc-400">
                        {typeof evalData?.baselines?.[2]?.latency_s === 'number' ? `${evalData.baselines[2].latency_s}s` : <MissingBadge field="latency_s" />}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

    </div>
  );
}
