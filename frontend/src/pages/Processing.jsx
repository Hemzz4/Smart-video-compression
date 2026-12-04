import React, { useEffect, useState } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { getVideoStatus, retryJob } from '../services/api';
import ProcessingPipeline from '../components/ProcessingPipeline';
import VideoInfo from '../components/VideoInfo';
import BeforeAfterPlayer from '../components/BeforeAfterPlayer';
import VideoChat from '../components/VideoChat';
import MetricsValidationCard from '../components/MetricsValidationCard';
import { formatMB, formatDuration, isLectureTopicsVisible, formatBitrateKbps, computeBitrateKbps } from '../utils/format';
import { motion, AnimatePresence } from 'framer-motion';
import { RefreshCw, AlertCircle, Sparkles, BookOpen, Clock, Download, Play, X, Check, ArrowRight, ExternalLink } from 'lucide-react';

export default function Processing() {
  const { jobId } = useParams();
  const navigate = useNavigate();

  const [jobData, setJobData] = useState(null);
  const [error, setError] = useState('');
  const [isRetrying, setIsRetrying] = useState(false);
  const [activeTab, setActiveTab] = useState('pipeline');
  const [previewTopic, setPreviewTopic] = useState(null);

  useEffect(() => {
    const eventSource = new EventSource(`http://127.0.0.1:8000/api/videos/stream/${jobId}`);

    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.error && data.status === 'failed') {
          // If the backend sends an explicit error dictionary key but no status update, wait
        }

        setJobData(data);
        setError('');

        if (data.status === 'completed') {
          setActiveTab(prev => (prev === 'pipeline' ? 'results' : prev));
          eventSource.close();
        } else if (
          data.status === 'failed' ||
          data.status === 'interrupted'
        ) {
          eventSource.close();
        }
      } catch (err) {
        console.error('Error parsing stream data:', err);
      }
    };

    eventSource.onerror = (err) => {
      console.error('Stream connection error:', err);
      // Don't close immediately, EventSource auto-reconnects
      // setError('Connection lost. Reconnecting...'); 
    };

    return () => {
      eventSource.close();
    };
  }, [jobId]);

  const handleRetryJob = async () => {
    setIsRetrying(true);
    try {
      await retryJob(jobId);
      // It will automatically pick up on the next interval tick, but we can clear error
      setError('');
    } catch (err) {
      setError("Failed to retry job. " + (err.response?.data?.detail || err.message));
    } finally {
      setIsRetrying(false);
    }
  };

  const getCompressionStats = () => {
    const results = jobData?.metadata?.compression_results;
    if (!results) return null;

    const orig = results.original_size_bytes || 1;
    const comp = results.compressed_size_bytes || 1;

    const saved = ((orig - comp) / orig) * 100;
    const ratio = orig / comp;

    const qCheck = jobData?.metadata?.quality_check;
    const outMeta = qCheck?.compressed_metadata;
    const calcFromVal = qCheck?.result_validation?.calculated_metrics || {};
    const psnrVal = results.psnr_db ?? calcFromVal.psnr_db ?? null;
    const ssimVal = results.ssim ?? calcFromVal.ssim ?? null;
    const vmafVal = results.vmaf ?? calcFromVal.vmaf ?? null;
    const qualityThresholdPassed =
      qCheck?.quality_threshold_passed ??
      calcFromVal.quality_threshold_passed ??
      (psnrVal != null && ssimVal != null ? psnrVal >= 28 && ssimVal >= 0.85 : null);

    const dur = outMeta?.duration ?? jobData?.metadata?.duration ?? null;
    const origDur = jobData?.metadata?.duration ?? dur;
    const outBitrateKbps =
      formatBitrateKbps(calcFromVal.output_bitrate_kbps ?? results.output_bitrate_kbps) ??
      formatBitrateKbps(outMeta?.video_bitrate ? outMeta.video_bitrate / 1000 : null) ??
      computeBitrateKbps(comp, dur);
    const origBitrateKbps =
      formatBitrateKbps(calcFromVal.original_bitrate_kbps ?? results.original_bitrate_kbps) ??
      formatBitrateKbps(jobData?.metadata?.video_bitrate ? jobData.metadata.video_bitrate / 1000 : null) ??
      computeBitrateKbps(orig, origDur);

    return {
      origStr: formatMB(orig),
      compStr: formatMB(comp),
      savedStr: saved > 0 ? saved.toFixed(2) + '%' : '0.00%',
      ratioStr: ratio.toFixed(2) + 'x',
      durationStr: dur != null ? formatDuration(dur) : 'Missing: duration',
      integrity: (qCheck?.integrity_status || qCheck?.status) === 'passed' ? 'Passed' : qCheck?.status === 'warning' ? 'Warning' : 'Failed',
      qualityLabel:
        qualityThresholdPassed === true
          ? 'Passed'
          : qualityThresholdPassed === false
            ? 'Below threshold'
            : 'Missing: quality',
      qualityTone:
        qualityThresholdPassed === true
          ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
          : qualityThresholdPassed === false
            ? 'bg-amber-500/20 text-amber-400 border border-amber-500/30'
            : 'bg-zinc-800 text-zinc-400 border border-white/10',
      compressionMode: results.compression_mode === 'adaptive_jasper' ? 'Adaptive' : 'Fixed CRF',
      crfUsed: results.crf_used ?? jobData?.metadata?.optimization_plan?.crf ?? null,
      validation: qCheck?.result_validation || null,
      fallbackMetrics: {
        original_size_bytes: orig,
        output_size_bytes: comp,
        original_duration_s: jobData?.metadata?.duration ?? null,
        output_duration_s: outMeta?.duration ?? null,
        output_resolution: outMeta?.resolution ?? null,
        output_video_codec: outMeta?.video_codec?.toUpperCase() || null,
        original_bitrate_kbps: origBitrateKbps,
        output_bitrate_kbps: outBitrateKbps,
        encode_time_sec: results.encode_time_sec ?? null,
        crf_used: results.crf_used ?? jobData?.metadata?.optimization_plan?.crf ?? null,
        compression_mode: results.compression_mode || 'fixed_crf',
        execution_path: results.execution_path || 'FIXED_CRF',
        path_verified: results.path_verified ?? !results.fallback_used,
        fallback_used: results.fallback_used ?? false,
        fallback_reason: results.fallback_reason || null,
        psnr_db: psnrVal,
        ssim: ssimVal,
        vmaf: vmafVal,
        budget_bytes: calcFromVal.budget_bytes ?? results.budget_bytes ?? orig,
        budget_met:
          calcFromVal.budget_met ??
          results.budget_met ??
          (orig != null && comp != null ? comp <= (calcFromVal.budget_bytes ?? results.budget_bytes ?? orig) : null),
        segment_allocations: results.segment_allocations ?? null,
      },
      res: outMeta?.resolution || 'Unknown',
      vCodec: outMeta?.video_codec?.toUpperCase() || 'Unknown',
      aCodec: outMeta?.audio_codec?.toUpperCase() || 'None'
    };
  };

  const stats = getCompressionStats();

  const isFixedSingleScreen = jobData?.status === 'completed' && activeTab === 'results' && Boolean(stats);

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -12 }}
      transition={{ duration: 0.25 }}
      className={
        isFixedSingleScreen
          ? 'w-full lg:h-[calc(100vh-2rem)] flex flex-col gap-3 overflow-x-hidden lg:overflow-hidden py-1'
          : 'py-6 w-full flex flex-col md:flex-row gap-6'
      }
    >
      {isFixedSingleScreen ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3 bg-zinc-950/80 border border-white/10 rounded-2xl px-4 py-2.5 backdrop-blur-xl shrink-0">
            <div className="flex items-center gap-4 flex-wrap">
              <h2 className="text-lg sm:text-xl font-extrabold tracking-tight bg-gradient-to-r from-indigo-400 via-purple-400 to-emerald-400 bg-clip-text text-transparent">
                SMART VIDEO COMPRESSION
              </h2>

              <div className="flex bg-zinc-900/90 p-1 rounded-xl border border-white/5 items-center gap-1">
                <button
                  onClick={() => setActiveTab('results')}
                  className="px-3 py-1.5 rounded-lg text-xs font-bold bg-indigo-500/20 text-indigo-300"
                >
                  Results &amp; Download
                </button>
                {isLectureTopicsVisible(jobData?.metadata) && (
                  <Link
                    to={`/topics/${jobId}`}
                    className="px-3 py-1.5 rounded-lg text-xs font-bold text-indigo-300 hover:text-white hover:bg-indigo-500/10 flex items-center gap-1"
                  >
                    <BookOpen className="w-3.5 h-3.5" />
                    <span>Topics ({jobData?.metadata?.topics?.length || 0})</span>
                  </Link>
                )}
                <button
                  onClick={() => setActiveTab('chat')}
                  className="px-3 py-1.5 rounded-lg text-xs font-bold text-zinc-400 hover:text-zinc-200 flex items-center gap-1.5"
                >
                  <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
                  Video QA
                </button>
                <button
                  onClick={() => setActiveTab('pipeline')}
                  className="px-3 py-1.5 rounded-lg text-xs font-bold text-zinc-400 hover:text-zinc-200"
                >
                  Pipeline Log
                </button>
              </div>
            </div>

            <div className="flex items-center gap-2 flex-wrap">
              <a
                href={`http://127.0.0.1:8000/api/videos/download/${jobId}`}
                download
                className="px-3.5 py-2 rounded-xl text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white flex items-center gap-1.5 shadow-md shadow-indigo-600/25 transition-all"
              >
                <Download className="w-3.5 h-3.5" />
                Download Optimized
              </a>
              <Link
                to={`/video-qa?jobId=${jobId}`}
                className="px-3.5 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-500 text-white flex items-center gap-1.5 shadow-md shadow-emerald-600/25 transition-all"
              >
                <Sparkles className="w-3.5 h-3.5" />
                Video QA
              </Link>
              {jobData?.metadata?.highlight_file && (
                <a
                  href={`http://127.0.0.1:8000/api/videos/download/highlight/${jobId}`}
                  download
                  className="px-3.5 py-2 rounded-xl text-xs font-bold bg-zinc-900 hover:bg-zinc-800 border border-emerald-500/30 text-emerald-300 flex items-center gap-1.5 transition-all"
                >
                  <Play className="w-3.5 h-3.5" />
                  Highlight Reel
                </a>
              )}
            </div>
          </div>

          <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-8 flex flex-col gap-3 min-h-0 bg-zinc-950/80 border border-indigo-500/30 rounded-2xl p-4 shadow-[0_0_40px_rgba(99,102,241,0.12)] backdrop-blur-2xl overflow-hidden relative">
              <div className="absolute top-0 left-0 w-full h-1 bg-gradient-to-r from-indigo-500 via-purple-500 to-emerald-500"></div>

              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 shrink-0">
                <div className="bg-zinc-900/60 px-3.5 py-2.5 rounded-xl border border-white/5">
                  <p className="text-zinc-500 text-[10px] uppercase tracking-widest font-bold">Original Size</p>
                  <p className="text-zinc-200 font-mono text-lg sm:text-xl font-bold mt-0.5">{stats.origStr}</p>
                </div>
                <div className="bg-emerald-950/30 px-3.5 py-2.5 rounded-xl border border-emerald-500/30">
                  <p className="text-emerald-500/80 text-[10px] uppercase tracking-widest font-bold">Compressed Size</p>
                  <p className="text-emerald-400 font-mono text-lg sm:text-xl font-bold mt-0.5">{stats.compStr}</p>
                </div>
                <div className="bg-indigo-950/30 px-3.5 py-2.5 rounded-xl border border-indigo-500/30">
                  <p className="text-indigo-400/80 text-[10px] uppercase tracking-widest font-bold">Space Saved</p>
                  <p className="text-indigo-400 font-mono text-lg sm:text-xl font-bold mt-0.5">{stats.savedStr}</p>
                </div>
                <div className="bg-zinc-900/60 px-3.5 py-2.5 rounded-xl border border-white/5">
                  <p className="text-zinc-500 text-[10px] uppercase tracking-widest font-bold">Ratio</p>
                  <p className="text-zinc-300 font-mono text-lg sm:text-xl font-bold mt-0.5">{stats.ratioStr}</p>
                </div>
                <div className="col-span-2 sm:col-span-1 bg-zinc-900/60 px-3.5 py-2.5 rounded-xl border border-white/5">
                  <p className="text-zinc-500 text-[10px] uppercase tracking-widest font-bold">Duration</p>
                  <p className="text-zinc-200 font-mono text-lg sm:text-xl font-bold mt-0.5">{stats.durationStr}</p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2.5 text-xs bg-zinc-900/40 px-3.5 py-2 rounded-xl border border-white/5 shrink-0">
                <span className="text-zinc-400 flex items-center gap-1.5">Integrity <strong className={`px-2 py-0.5 rounded text-[11px] font-bold ${stats.integrity === 'Passed' ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30' : stats.integrity === 'Warning' ? 'bg-amber-500/20 text-amber-400 border border-amber-500/30' : 'bg-red-500/20 text-red-400 border border-red-500/30'}`}>{stats.integrity}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400 flex items-center gap-1.5">Quality <strong className={`px-2 py-0.5 rounded text-[11px] font-bold ${stats.qualityTone}`}>{stats.qualityLabel}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Mode <strong className="text-indigo-300 ml-1">{stats.compressionMode}{stats.crfUsed ? ` (CRF ${stats.crfUsed})` : ''}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Resolution <strong className="text-zinc-200 ml-1">{stats.res}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Video <strong className="text-zinc-200 ml-1">{stats.vCodec}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Audio <strong className="text-zinc-200 ml-1">{stats.aCodec}</strong></span>
              </div>

              {stats.validation && (
                <div className="flex-1 min-h-0 overflow-y-auto pr-1 custom-scrollbar">
                  <MetricsValidationCard
                    validation={stats.validation}
                    fallbackMetrics={stats.fallbackMetrics}
                    title="Validation"
                    dense
                  />
                </div>
              )}
            </div>

            <div className="lg:col-span-4 flex flex-col gap-3 min-h-0 overflow-y-auto pr-0.5 custom-scrollbar">
              <div className="glass-panel p-3 shrink-0 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-zinc-200">Visual Comparison</span>
                  <span className="text-[10px] text-zinc-500 font-mono">Drag slider</span>
                </div>
                <BeforeAfterPlayer
                  originalUrl={`http://127.0.0.1:8000/api/videos/download/original/${jobId}`}
                  compressedUrl={`http://127.0.0.1:8000/api/videos/download/${jobId}`}
                  compact
                />
              </div>

              <div className="flex-1 min-h-0">
                <VideoInfo metadata={jobData?.metadata} jobId={jobId} compact />
              </div>
            </div>
          </div>
        </>
      ) : (
        <>

      {/* Processing Pipeline */}
      <div className="flex-1">

        <h2 className="text-4xl md:text-5xl font-extrabold mb-8 tracking-tight bg-gradient-to-r from-indigo-400 via-purple-400 to-emerald-400 bg-clip-text text-transparent animate-pulse" style={{ animationDuration: '4s' }}>
          SMART VIDEO COMPRESSION
        </h2>

        {error && (
          <div className="bg-red-500/10 border border-red-500/50 text-red-400 p-4 rounded-xl mb-6 flex justify-between items-center">
            <span>{error}</span>
            <button
              onClick={handleRetryJob}
              disabled={isRetrying}
              className="px-4 py-2 bg-red-500/20 hover:bg-red-500/30 text-red-300 rounded-lg flex items-center gap-2 transition-colors disabled:opacity-50"
            >
              <RefreshCw className={`w-4 h-4 ${isRetrying ? 'animate-spin' : ''}`} />
              {isRetrying ? 'Retrying...' : 'Retry'}
            </button>
          </div>
        )}

        {/* Tab Navigation - Always visible so user can access Compression GPT anytime */}
        <div className="flex bg-zinc-950/80 p-1.5 rounded-xl border border-white/5 w-fit mb-8 shadow-inner overflow-x-auto max-w-full custom-scrollbar items-center gap-1.5">
          {jobData?.status === 'completed' && (
            <button
              onClick={() => setActiveTab('results')}
              className={`px-5 py-2.5 rounded-lg text-sm font-bold transition-all duration-300 whitespace-nowrap ${activeTab === 'results' ? 'bg-indigo-500/20 text-indigo-300 shadow-[inset_0_0_10px_rgba(99,102,241,0.2)]' : 'text-zinc-500 hover:text-zinc-300'}`}
            >
              Results & Download
            </button>
          )}

          {/* Link to Dedicated Lecture Topics Page */}
          {isLectureTopicsVisible(jobData?.metadata) && (
            <Link
              to={`/topics/${jobId}`}
              className="px-5 py-2.5 rounded-lg text-sm font-bold transition-all duration-300 whitespace-nowrap flex items-center gap-2 bg-gradient-to-r from-indigo-600/20 to-purple-600/20 text-indigo-300 hover:text-white border border-indigo-500/30 hover:border-indigo-400 hover:scale-105"
            >
              <BookOpen className="w-4 h-4 text-indigo-400" />
              <span>Lecture Topics Page ({jobData?.metadata?.topics?.length || 0})</span>
              <ArrowRight className="w-3.5 h-3.5 text-indigo-400" />
            </Link>
          )}

          <button
            onClick={() => setActiveTab('chat')}
            className={`px-6 py-2.5 rounded-lg text-sm font-bold transition-all duration-300 whitespace-nowrap flex items-center gap-2 ${activeTab === 'chat' ? 'bg-purple-500/20 text-purple-300 shadow-[inset_0_0_10px_rgba(168,85,247,0.2)]' : 'text-zinc-400 hover:text-zinc-200'}`}
          >
            <Sparkles className="w-4 h-4 text-emerald-400" />
            Video QA
          </button>
          <button
            onClick={() => setActiveTab('pipeline')}
            className={`px-6 py-2.5 rounded-lg text-sm font-bold transition-all duration-300 whitespace-nowrap ${activeTab === 'pipeline' ? 'bg-zinc-800 text-zinc-200 shadow-inner' : 'text-zinc-500 hover:text-zinc-300'}`}
          >
            {jobData?.status === 'completed' ? 'Pipeline Log' : 'Processing Pipeline'}
          </button>
        </div>

        {/* Tab Content: Pipeline */}
        {activeTab === 'pipeline' && (
          <ProcessingPipeline
            currentStage={jobData?.stage_number || 1}
            progress={jobData?.progress || 0}
            status={jobData?.status || 'processing'}
            message={jobData?.message}
            metadata={jobData?.metadata}
            jobId={jobId}
            stats={stats}
            onOpenChat={() => setActiveTab('chat')}
          />
        )}

        {/* Tab Content: Video Q&A Chat */}
        {activeTab === 'chat' && (
          <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
            <VideoChat jobId={jobId} />
          </motion.div>
        )}

        {(jobData?.status === 'failed' || jobData?.status === 'interrupted') && activeTab === 'pipeline' && (
          <motion.div
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-6 p-6 bg-red-950/30 border border-red-900/50 rounded-xl text-center"
          >
            <AlertCircle className="w-12 h-12 text-red-500 mx-auto mb-4 opacity-80" />
            <h3 className="text-xl font-bold text-red-400 mb-2">Job Failed</h3>
            <p className="text-red-300/80 mb-6 max-w-md mx-auto">
              {jobData.error || "The processing job was interrupted or encountered an error."}
            </p>
            <button
              onClick={handleRetryJob}
              disabled={isRetrying}
              className="px-6 py-3 bg-red-600 hover:bg-red-500 text-white font-medium rounded-xl flex items-center justify-center gap-2 mx-auto transition-colors shadow-lg shadow-red-900/20 disabled:opacity-50"
            >
              <RefreshCw className={`w-5 h-5 ${isRetrying ? 'animate-spin' : ''}`} />
              {isRetrying ? 'Retrying...' : 'Retry Job'}
            </button>
          </motion.div>
        )}

        {jobData?.status === 'completed' && activeTab === 'results' && stats && (
          <motion.div
            initial={{ opacity: 0, y: 20, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ type: "spring", bounce: 0.4 }}
            className="relative bg-zinc-950/80 border border-indigo-500/30 rounded-3xl p-8 shadow-[0_0_50px_rgba(99,102,241,0.15)] backdrop-blur-2xl overflow-hidden group space-y-8"
          >
            <div className="absolute top-0 left-0 w-full h-1 bg-gradient-to-r from-indigo-500 via-purple-500 to-emerald-500"></div>
            <div className="absolute inset-0 bg-gradient-to-br from-indigo-500/5 to-purple-500/5 opacity-0 group-hover:opacity-100 transition-opacity duration-700"></div>

            <div className="relative z-10">
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 mb-8">
                <div className="bg-zinc-900/60 p-4 sm:p-5 rounded-2xl border border-white/5 hover:border-zinc-500/30 transition-colors shadow-inner group/stat">
                  <p className="text-zinc-500 text-[10px] uppercase tracking-widest font-bold mb-2 group-hover/stat:text-zinc-400 transition-colors">Original Size</p>
                  <p className="text-zinc-200 font-mono text-xl sm:text-2xl group-hover/stat:scale-105 transition-transform origin-left">{stats.origStr}</p>
                </div>

                <div className="bg-emerald-950/30 p-4 sm:p-5 rounded-2xl border border-emerald-500/30 hover:border-emerald-400/50 transition-colors shadow-[inset_0_0_20px_rgba(16,185,129,0.05)] group/stat relative overflow-hidden">
                  <div className="absolute top-0 right-0 w-16 h-16 bg-emerald-500/10 rounded-full blur-xl -mr-8 -mt-8"></div>
                  <p className="text-emerald-500/80 text-[10px] uppercase tracking-widest font-bold mb-2 group-hover/stat:text-emerald-400 transition-colors relative z-10">Compressed Size</p>
                  <p className="text-emerald-400 font-mono text-xl sm:text-2xl font-bold group-hover/stat:scale-105 transition-transform origin-left relative z-10 drop-shadow-[0_0_8px_rgba(52,211,153,0.4)]">{stats.compStr}</p>
                </div>

                <div className="bg-indigo-950/30 p-4 sm:p-5 rounded-2xl border border-indigo-500/30 hover:border-indigo-400/50 transition-colors shadow-[inset_0_0_20px_rgba(99,102,241,0.05)] group/stat relative overflow-hidden">
                  <div className="absolute top-0 right-0 w-16 h-16 bg-indigo-500/10 rounded-full blur-xl -mr-8 -mt-8"></div>
                  <p className="text-indigo-400/80 text-[10px] uppercase tracking-widest font-bold mb-2 group-hover/stat:text-indigo-400 transition-colors relative z-10">Space Saved</p>
                  <p className="text-indigo-400 font-mono text-xl sm:text-2xl font-bold group-hover/stat:scale-105 transition-transform origin-left relative z-10 drop-shadow-[0_0_8px_rgba(99,102,241,0.4)]">{stats.savedStr}</p>
                </div>

                <div className="bg-zinc-900/60 p-4 sm:p-5 rounded-2xl border border-white/5 hover:border-zinc-500/30 transition-colors shadow-inner group/stat">
                  <p className="text-zinc-500 text-[10px] uppercase tracking-widest font-bold mb-2 group-hover/stat:text-zinc-400 transition-colors">Ratio</p>
                  <p className="text-zinc-300 font-mono text-xl sm:text-2xl group-hover/stat:scale-105 transition-transform origin-left">{stats.ratioStr}</p>
                </div>

                <div className="col-span-2 sm:col-span-1 bg-zinc-900/60 p-4 sm:p-5 rounded-2xl border border-white/5 hover:border-zinc-500/30 transition-colors shadow-inner group/stat">
                  <p className="text-zinc-500 text-[10px] uppercase tracking-widest font-bold mb-2 group-hover/stat:text-zinc-400 transition-colors">Duration</p>
                  <p className="text-zinc-200 font-mono text-xl sm:text-2xl group-hover/stat:scale-105 transition-transform origin-left">{stats.durationStr}</p>
                </div>
              </div>

              <div className="flex flex-wrap gap-3 sm:gap-4 text-sm bg-zinc-900/40 p-5 rounded-2xl mb-6 border border-white/5 backdrop-blur-md">
                <span className="text-zinc-400 flex items-center gap-2">Integrity <strong className={`px-2 py-0.5 rounded text-xs font-bold ${stats.integrity === 'Passed' ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30' : stats.integrity === 'Warning' ? 'bg-amber-500/20 text-amber-400 border border-amber-500/30' : 'bg-red-500/20 text-red-400 border border-red-500/30'}`}>{stats.integrity}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400 flex items-center gap-2">Quality <strong className={`px-2 py-0.5 rounded text-xs font-bold ${stats.qualityTone}`}>{stats.qualityLabel}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Mode <strong className="text-indigo-300 ml-1">{stats.compressionMode}{stats.crfUsed ? ` (CRF ${stats.crfUsed})` : ''}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Resolution <strong className="text-zinc-200 ml-1">{stats.res}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Video <strong className="text-zinc-200 ml-1">{stats.vCodec}</strong></span>
                <span className="text-zinc-600">|</span>
                <span className="text-zinc-400">Audio <strong className="text-zinc-200 ml-1">{stats.aCodec}</strong></span>
              </div>

              {stats.validation && (
                <div className="mb-8">
                  <MetricsValidationCard
                    validation={stats.validation}
                    fallbackMetrics={stats.fallbackMetrics}
                    title="Validation"
                  />
                </div>
              )}

              {/* Lecture Topic Segments & Downloads */}
              {isLectureTopicsVisible(jobData?.metadata) && (
                <div className="bg-gradient-to-r from-indigo-950/50 via-purple-950/30 to-zinc-950/50 p-5 rounded-2xl mb-8 border border-indigo-500/30 backdrop-blur-md text-left">
                  <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
                    <div className="flex items-center gap-2.5">
                      <div className="bg-indigo-500/20 p-2 rounded-lg text-indigo-400">
                        <BookOpen className="w-4 h-4" />
                      </div>
                      <div>
                        <h4 className="text-base font-bold text-white">Lecture Topic Clips</h4>
                        <p className="text-xs text-zinc-400">Download specific topic segments detected in this lecture:</p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-indigo-500/10 text-indigo-300 border border-indigo-500/20">
                        {jobData.metadata.topics.length} {jobData.metadata.topics.length === 1 ? 'Topic' : 'Topics'}
                      </span>
                      <Link
                        to={`/topics/${jobId}`}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold text-white bg-indigo-600 hover:bg-indigo-500 shadow-sm shadow-indigo-600/30 transition-all hover:scale-105"
                      >
                        <span>Open on Next Page</span>
                        <ArrowRight className="w-3.5 h-3.5" />
                      </Link>
                    </div>
                  </div>

                  <div className="text-[11px] text-zinc-300 bg-indigo-500/10 border border-indigo-500/20 px-3 py-1.5 rounded-xl flex items-center gap-2 mb-4">
                    <Check className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                    <span><strong>Universal Laptop Compatibility:</strong> Standard MP4 (H.264 Main Profile + AAC 44.1kHz). Plays natively in Windows Media Player, Films & TV, Mac, and mobile.</span>
                  </div>

                  <div className="grid sm:grid-cols-2 gap-3">
                    {jobData.metadata.topics.map((t, idx) => {
                      const startSec = Math.round(t.start_time);
                      const endSec = Math.round(t.end_time);
                      const clipUrl = `http://127.0.0.1:8000/api/videos/download/segment/${jobId}?start_time=${t.start_time}&end_time=${t.end_time}&title=${encodeURIComponent(t.title)}`;

                      return (
                        <div key={idx} className="p-3.5 rounded-xl bg-zinc-900/80 border border-white/5 flex flex-col justify-between gap-3 hover:border-indigo-500/30 transition-all">
                          <div>
                            <div className="flex items-center justify-between gap-2 mb-1">
                              <span className="text-xs font-bold text-indigo-400">Topic {t.topic_id || idx + 1}</span>
                              <span className="text-[11px] font-mono text-zinc-400 bg-zinc-800 px-2 py-0.5 rounded flex items-center gap-1">
                                <Clock className="w-3 h-3 text-indigo-400" />
                                {t.start_formatted || `${startSec}s`} - {t.end_formatted || `${endSec}s`}
                              </span>
                            </div>
                            <h5 className="text-sm font-semibold text-zinc-200 line-clamp-1">{t.title}</h5>
                            {t.summary && (
                              <p className="text-xs text-zinc-400 mt-1 line-clamp-2 leading-relaxed">{t.summary}</p>
                            )}
                          </div>
                          <div className="flex items-center gap-2 pt-1">
                            <button
                              type="button"
                              onClick={() => setPreviewTopic(t)}
                              className="inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-xs font-semibold bg-zinc-800 hover:bg-zinc-700 text-zinc-200 border border-white/10 transition-all hover:scale-105 active:scale-95"
                            >
                              <Play className="w-3 h-3 text-indigo-400 fill-indigo-400" />
                              Preview
                            </button>
                            <a
                              href={clipUrl}
                              download
                              className="flex-1 inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white transition-all shadow-sm shadow-indigo-600/30 hover:scale-[1.02] active:scale-[0.98]"
                            >
                              <Download className="w-3.5 h-3.5" />
                              Download Clip
                            </a>
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  {/* In-Browser Preview Modal */}
                  <AnimatePresence>
                    {previewTopic && (
                      <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
                        <motion.div
                          initial={{ opacity: 0, scale: 0.95 }}
                          animate={{ opacity: 1, scale: 1 }}
                          exit={{ opacity: 0, scale: 0.95 }}
                          className="bg-zinc-950 border border-indigo-500/30 rounded-2xl p-5 max-w-xl w-full shadow-2xl relative text-left"
                        >
                          <button
                            onClick={() => setPreviewTopic(null)}
                            className="absolute top-4 right-4 p-1.5 rounded-lg bg-zinc-900 text-zinc-400 hover:text-white border border-white/10 transition-colors"
                          >
                            <X className="w-4 h-4" />
                          </button>
                          <div className="flex items-center gap-2 mb-1">
                            <span className="text-xs font-bold text-indigo-400">Topic {previewTopic.topic_id}</span>
                            <span className="text-xs text-zinc-500 font-mono">({previewTopic.start_formatted} — {previewTopic.end_formatted})</span>
                          </div>
                          <h4 className="text-base font-bold text-white mb-3 pr-8">
                            {previewTopic.title}
                          </h4>

                          <div className="rounded-xl overflow-hidden bg-black aspect-video border border-white/10 mb-4">
                            <video
                              src={`http://127.0.0.1:8000/api/videos/preview/segment/${jobId}?start_time=${previewTopic.start_time}&end_time=${previewTopic.end_time}`}
                              controls
                              autoPlay
                              className="w-full h-full object-contain"
                            />
                          </div>

                          <div className="flex items-center justify-between flex-wrap gap-2 pt-2 border-t border-white/5">
                            <span className="text-xs text-emerald-400 flex items-center gap-1 font-medium">
                              <Check className="w-3.5 h-3.5" /> Universal Windows MP4 (H.264 / AAC)
                            </span>
                            <a
                              href={`http://127.0.0.1:8000/api/videos/download/segment/${jobId}?start_time=${previewTopic.start_time}&end_time=${previewTopic.end_time}&title=${encodeURIComponent(previewTopic.title)}`}
                              download
                              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white shadow-md shadow-indigo-600/30 transition-all hover:scale-105"
                            >
                              <Download className="w-3.5 h-3.5" />
                              Download This Clip
                            </a>
                          </div>
                        </motion.div>
                      </div>
                    )}
                  </AnimatePresence>
                </div>
              )}

              <h4 className="text-xl font-bold text-white mb-4 text-center mt-6">Visual Comparison</h4>
              <BeforeAfterPlayer
                originalUrl={`http://127.0.0.1:8000/api/videos/download/original/${jobId}`}
                compressedUrl={`http://127.0.0.1:8000/api/videos/download/${jobId}`}
              />

              <div className="flex flex-col sm:flex-row justify-center items-center gap-4 mt-8">
                <div className="relative group/btn w-full sm:w-auto">
                  <div className="absolute -inset-1 bg-gradient-to-r from-indigo-500 via-purple-500 to-pink-500 rounded-full blur-md opacity-40 group-hover/btn:opacity-100 transition duration-500 group-hover/btn:duration-200 animate-gradient bg-[length:200%_auto]"></div>
                  <a
                    href={`http://127.0.0.1:8000/api/videos/download/${jobId}`}
                    download
                    className="relative bg-zinc-950/80 backdrop-blur-xl border border-indigo-500/50 hover:border-indigo-400 text-white font-bold py-4 px-8 rounded-full transition-all duration-300 flex items-center gap-3 w-full sm:w-auto justify-center shadow-[inset_0_1px_0_rgba(255,255,255,0.1)] hover:shadow-[0_0_20px_rgba(99,102,241,0.4)] hover:-translate-y-0.5"
                  >
                    <svg className="w-5 h-5 text-indigo-400 group-hover/btn:text-white transition-colors group-hover/btn:animate-bounce" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
                    </svg>
                    Download Optimized Video
                  </a>
                </div>

                <Link
                  to={`/video-qa?jobId=${jobId}`}
                  className="relative bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white font-bold py-4 px-8 rounded-full transition-all duration-300 flex items-center gap-2.5 w-full sm:w-auto justify-center shadow-lg shadow-emerald-600/30 hover:shadow-emerald-500/40 hover:-translate-y-0.5"
                >
                  <Sparkles className="w-5 h-5 text-white" />
                  <span>Interactive Video QA</span>
                  <ArrowRight className="w-4 h-4 ml-1" />
                </Link>

                {jobData?.metadata?.highlight_file && (
                  <div className="relative group/btn2 w-full sm:w-auto">
                    <div className="absolute -inset-1 bg-gradient-to-r from-emerald-500 to-teal-500 rounded-full blur-md opacity-30 group-hover/btn2:opacity-80 transition duration-500 group-hover/btn2:duration-200"></div>
                    <a
                      href={`http://127.0.0.1:8000/api/videos/download/highlight/${jobId}`}
                      download
                      className="relative bg-zinc-950/90 backdrop-blur-xl border border-emerald-500/40 hover:border-emerald-400 text-white font-bold py-4 px-8 rounded-full transition-all duration-300 flex items-center gap-3 w-full sm:w-auto justify-center shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] hover:-translate-y-0.5"
                    >
                      <svg className="w-5 h-5 text-emerald-400 group-hover/btn2:text-white transition-colors" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z" />
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                      </svg>
                      Download Highlight Reel
                    </a>
                  </div>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </div>

      {/* Video Information */}
      <div className="w-full md:w-96 flex-shrink-0">
        <VideoInfo metadata={jobData?.metadata} jobId={jobId} />
      </div>
        </>
      )}

    </motion.div>
  );
}