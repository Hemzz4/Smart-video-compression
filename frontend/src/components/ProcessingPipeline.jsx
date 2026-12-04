import React, { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  Check, Loader2, XCircle, Terminal, Activity, Cpu, Wand2, 
  ArrowDownToLine, Zap, ShieldCheck, ChevronLeft, ChevronRight, 
  Sparkles, Download, Play, Film, Clock, Eye, Layers
} from 'lucide-react';
import MetricsValidationCard from './MetricsValidationCard';
import { formatMB, formatDuration, isLectureTopicsVisible } from '../utils/format';

const STAGES = [
  { id: 1, label: 'Video Ready', icon: ArrowDownToLine },
  { id: 2, label: 'Understanding Video', icon: Activity },
  { id: 3, label: 'Finding Important Content', icon: Zap },
  { id: 4, label: 'Optimization Plan', icon: Wand2 },
  { id: 5, label: 'Compressing Video', icon: Cpu },
  { id: 6, label: 'Checking Quality', icon: ShieldCheck },
  { id: 7, label: 'Ready to Download', icon: Check },
];

export default function ProcessingPipeline({
  currentStage = 1,
  progress = 0,
  status = 'processing',
  message = '',
  metadata = null,
  jobId = '',
  onOpenChat = null,
  stats = null
}) {
  // Slide state: user can browse any stage as a separate slide
  const [activeSlide, setActiveSlide] = useState(currentStage);
  const [slideDirection, setSlideDirection] = useState(1);
  const [userBrowsing, setUserBrowsing] = useState(false);

  // Automatically advance slide when stage progresses, unless user is manually viewing an earlier slide
  useEffect(() => {
    if (!userBrowsing) {
      setSlideDirection(currentStage > activeSlide ? 1 : -1);
      setActiveSlide(currentStage);
    }
  }, [currentStage]);

  const isFailed = status === 'failed';
  const stageInfo = STAGES.find(s => s.id === activeSlide) || STAGES[0];
  const StageIcon = stageInfo.icon;

  const goToSlide = (newSlideId) => {
    if (newSlideId < 1 || newSlideId > 7) return;
    setUserBrowsing(newSlideId !== currentStage);
    setSlideDirection(newSlideId > activeSlide ? 1 : -1);
    setActiveSlide(newSlideId);
  };

  const formatBytes = (bytes) => {
    return formatMB(bytes);
  };

  const sceneAnalysis = metadata?.scene_analysis || {};
  const repFrames = sceneAnalysis.representative_frames || [];
  const optPlan = metadata?.optimization_plan || {};

  return (
    <div className="glass-panel relative overflow-hidden flex flex-col shadow-2xl rounded-3xl border border-white/10">
      {/* Background Ambient Glows */}
      <div className="absolute top-0 right-0 w-96 h-96 bg-indigo-500/10 rounded-full blur-3xl -mr-48 -mt-48 pointer-events-none"></div>
      <div className="absolute bottom-0 left-0 w-96 h-96 bg-purple-500/10 rounded-full blur-3xl -ml-48 -mb-48 pointer-events-none"></div>

      {/* Top Slide Navigation Stepper */}
      <div className="px-6 sm:px-8 pt-6 pb-4 relative z-10 border-b border-white/5 bg-zinc-950/40 backdrop-blur-md">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xs font-bold uppercase tracking-wider text-indigo-400">
              Slide {activeSlide} of 7:
            </span>
            <span className="text-sm font-bold text-white">
              {stageInfo.label}
            </span>
            {(metadata?.optimization_plan?.context_applied || metadata?.context_compression?.enabled) && (
              <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 flex items-center gap-1 ml-2">
                <Sparkles className="w-3 h-3 text-emerald-400" />
                Context: {metadata?.optimization_plan?.context_category || metadata?.context_compression?.category || 'Active'}
              </span>
            )}
          </div>

          {/* Slide Arrow Controls */}
          <div className="flex items-center gap-2">
            {userBrowsing && (
              <button
                onClick={() => {
                  setUserBrowsing(false);
                  goToSlide(currentStage);
                }}
                className="text-[11px] font-semibold text-indigo-400 hover:text-indigo-300 px-2.5 py-1 rounded-lg bg-indigo-500/10 border border-indigo-500/20 mr-1"
              >
                Jump to Live Stage
              </button>
            )}
            <button
              onClick={() => goToSlide(activeSlide - 1)}
              disabled={activeSlide <= 1}
              className="p-1.5 rounded-lg bg-zinc-900 border border-white/10 hover:border-white/20 text-zinc-300 disabled:opacity-30 disabled:cursor-not-allowed transition-all"
              title="Previous Slide"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <button
              onClick={() => goToSlide(activeSlide + 1)}
              disabled={activeSlide >= 7}
              className="p-1.5 rounded-lg bg-zinc-900 border border-white/10 hover:border-white/20 text-zinc-300 disabled:opacity-30 disabled:cursor-not-allowed transition-all"
              title="Next Slide"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* 7 Interactive Stage Pills (Clickable Slide Tabs) */}
        <div className="flex items-center justify-between gap-1.5 sm:gap-2">
          {STAGES.map((stage) => {
            const isCompleted = currentStage > stage.id || (currentStage === stage.id && progress === 100);
            const isCurrent = currentStage === stage.id && !isFailed;
            const isSelected = activeSlide === stage.id;
            const isError = currentStage === stage.id && isFailed;

            let barColor = 'bg-zinc-800 border-white/5';
            if (isCompleted) barColor = 'bg-emerald-500 border-emerald-400 shadow-[0_0_8px_rgba(16,185,129,0.4)]';
            if (isCurrent) barColor = 'bg-indigo-500 border-indigo-400 animate-pulse shadow-[0_0_10px_rgba(99,102,241,0.5)]';
            if (isError) barColor = 'bg-red-500 border-red-400 shadow-[0_0_8px_rgba(239,68,68,0.5)]';

            return (
              <button
                key={stage.id}
                onClick={() => goToSlide(stage.id)}
                className={`flex-1 flex flex-col gap-1.5 relative group transition-all py-1 focus:outline-none ${
                  isSelected ? 'scale-105' : 'hover:opacity-80'
                }`}
                title={`Slide ${stage.id}: ${stage.label}`}
              >
                <div className={`h-2.5 w-full rounded-full transition-all duration-300 border ${barColor} ${
                  isSelected ? 'ring-2 ring-white/40 ring-offset-1 ring-offset-zinc-950' : ''
                }`}></div>
                <span className={`text-[10px] font-bold text-center truncate block transition-colors ${
                  isSelected ? 'text-white' : 'text-zinc-500 group-hover:text-zinc-300'
                }`}>
                  {stage.id}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Main Slide Presentation Area */}
      <div className="flex-1 p-6 sm:p-10 relative z-10 min-h-[440px] flex flex-col justify-center">
        <AnimatePresence mode="wait" custom={slideDirection}>
          <motion.div
            key={activeSlide}
            custom={slideDirection}
            initial={{ opacity: 0, x: slideDirection > 0 ? 40 : -40 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: slideDirection > 0 ? -40 : 40 }}
            transition={{ duration: 0.3 }}
            className="w-full flex flex-col items-center text-center"
          >
            {/* Slide Hero Icon */}
            <div className={`w-20 h-20 sm:w-24 sm:h-24 rounded-3xl flex items-center justify-center mb-6 relative ${
              isFailed && activeSlide === currentStage 
                ? 'bg-red-500/10 text-red-400 border border-red-500/30' 
                : currentStage > activeSlide || (currentStage === activeSlide && progress === 100)
                ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 shadow-[0_0_20px_rgba(16,185,129,0.2)]'
                : 'bg-indigo-500/10 text-indigo-400 border border-indigo-500/30 shadow-[0_0_20px_rgba(99,102,241,0.2)]'
            }`}>
              <div className="absolute inset-0 rounded-3xl blur-xl opacity-40 bg-current"></div>
              {isFailed && activeSlide === currentStage ? (
                <XCircle className="w-12 h-12 relative z-10" />
              ) : currentStage > activeSlide || (currentStage === activeSlide && progress === 100) ? (
                <Check className="w-12 h-12 text-emerald-400 relative z-10" />
              ) : (
                <StageIcon className="w-12 h-12 relative z-10 animate-pulse" />
              )}
            </div>

            {/* Slide Title */}
            <h2 className="text-2xl sm:text-3xl font-extrabold text-white tracking-tight mb-6">
              {stageInfo.label}
            </h2>

            {/* ---------------- SLIDE 1: Video Ready ---------------- */}
            {activeSlide === 1 && (
              <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-lg">
                <div className="bg-zinc-950/70 p-5 rounded-2xl border border-white/5 space-y-3 text-left">
                  <div className="flex justify-between items-center py-1 border-b border-white/5">
                    <span className="text-xs text-zinc-400">File Name</span>
                    <span className="text-xs font-semibold text-zinc-200 font-mono truncate max-w-[200px]">
                      {metadata?.filename || 'Uploaded Video'}
                    </span>
                  </div>
                  <div className="flex justify-between items-center py-1 border-b border-white/5">
                    <span className="text-xs text-zinc-400">Status</span>
                    {isFailed ? (
                      <span className="text-xs font-semibold text-red-400 flex items-center gap-1">
                        <XCircle className="w-3.5 h-3.5" /> Failed
                      </span>
                    ) : metadata?.size_bytes ? (
                      <span className="text-xs font-semibold text-emerald-400 flex items-center gap-1">
                        <Check className="w-3.5 h-3.5" /> Ready
                      </span>
                    ) : (
                      <span className="text-xs font-semibold text-indigo-400 flex items-center gap-1">
                        <Loader2 className="w-3.5 h-3.5 animate-spin" /> {message || 'Importing...'}
                      </span>
                    )}
                  </div>
                  <div className="flex justify-between items-center py-1">
                    <span className="text-xs text-zinc-400">File Size</span>
                    <span className="text-xs font-semibold text-zinc-200 font-mono">
                      {formatBytes(metadata?.size_bytes)}
                    </span>
                  </div>
                  {metadata?.video_title && (
                    <div className="flex justify-between items-center py-1 border-t border-white/5">
                      <span className="text-xs text-zinc-400">Title</span>
                      <span className="text-xs font-semibold text-indigo-300 truncate max-w-[200px]">
                        {metadata.video_title}
                      </span>
                    </div>
                  )}
                </div>
              </motion.div>
            )}

            {/* ---------------- SLIDE 2: Understanding Video ---------------- */}
            {activeSlide === 2 && (
              <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-lg">
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-left">
                  <div className="bg-zinc-950/70 p-3.5 rounded-xl border border-white/5">
                    <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Resolution</p>
                    <p className="text-sm font-bold text-zinc-200">{metadata?.resolution || 'Unknown'}</p>
                  </div>
                  <div className="bg-zinc-950/70 p-3.5 rounded-xl border border-white/5">
                    <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Duration</p>
                    <p className="text-sm font-bold text-zinc-200">{metadata?.duration ? formatDuration(metadata.duration) : '0.00 s'}</p>
                  </div>
                  <div className="bg-zinc-950/70 p-3.5 rounded-xl border border-white/5">
                    <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Framerate</p>
                    <p className="text-sm font-bold text-zinc-200">{metadata?.fps || 30} FPS</p>
                  </div>
                  <div className="bg-zinc-950/70 p-3.5 rounded-xl border border-white/5">
                    <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Video Codec</p>
                    <p className="text-sm font-bold text-indigo-300 font-mono">{metadata?.video_codec?.toUpperCase() || 'H264'}</p>
                  </div>
                  <div className="bg-zinc-950/70 p-3.5 rounded-xl border border-white/5">
                    <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Audio Codec</p>
                    <p className="text-sm font-bold text-zinc-300 font-mono">{metadata?.audio_codec?.toUpperCase() || 'AAC'}</p>
                  </div>
                  <div className="bg-zinc-950/70 p-3.5 rounded-xl border border-white/5">
                    <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Pixel Format</p>
                    <p className="text-sm font-bold text-zinc-300 font-mono">{metadata?.pixel_format || 'yuv420p'}</p>
                  </div>
                </div>
              </motion.div>
            )}

            {/* ---------------- SLIDE 3: Finding Important Content ---------------- */}
            {activeSlide === 3 && (
              <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-xl text-left space-y-4">
                <div className="grid grid-cols-2 gap-3 text-left">
                  <div className="bg-zinc-950/70 p-4 rounded-xl border border-white/5">
                    <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Detected Scenes</p>
                    <p className="text-2xl font-bold font-mono text-white">{sceneAnalysis.total_scenes || 1}</p>
                  </div>
                  <div className="bg-emerald-950/30 p-4 rounded-xl border border-emerald-500/20">
                    <p className="text-[10px] uppercase font-bold text-emerald-400 mb-1">Important Scenes</p>
                    <p className="text-2xl font-bold font-mono text-emerald-400">{sceneAnalysis.important_scenes || 1}</p>
                  </div>
                </div>

                {/* Representative scene frames */}
                {repFrames.length > 0 && (
                  <div className="bg-zinc-950/70 p-4 rounded-2xl border border-white/5 text-left">
                    <p className="text-xs font-bold text-zinc-300 mb-3 flex items-center gap-1.5">
                      <Film className="w-4 h-4 text-emerald-400" />
                      Keyframes:
                    </p>
                    <div className="grid grid-cols-3 gap-2.5">
                      {repFrames.map((framePath, idx) => (
                        <div key={idx} className="relative rounded-xl overflow-hidden aspect-video bg-black border border-white/10 group">
                          <img
                            src={`http://localhost:8000/api/videos/frames/${jobId}/${idx + 1}`}
                            alt={`Frame ${idx + 1}`}
                            className="w-full h-full object-cover group-hover:scale-105 transition-transform"
                            onError={(e) => {
                              e.target.style.display = 'none';
                            }}
                          />
                          <div className="absolute bottom-1 right-1 bg-black/80 text-[10px] px-1.5 py-0.5 rounded text-zinc-300 font-mono">
                            Scene {idx + 1}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </motion.div>
            )}

            {/* ---------------- SLIDE 4: Optimization Plan ---------------- */}
            {activeSlide === 4 && (
              <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-xl text-left">
                <div className="bg-zinc-950/80 p-5 rounded-2xl border border-indigo-500/30 shadow-[0_0_30px_rgba(99,102,241,0.15)] relative overflow-hidden">
                  <div className="absolute top-0 left-0 w-full h-1 bg-gradient-to-r from-emerald-500 via-indigo-500 to-purple-500"></div>

                  {/* Semantic Reasoning */}
                  {optPlan.global_reason && (
                    <div className="mb-4 p-3.5 bg-gradient-to-r from-indigo-950/70 via-purple-950/40 to-zinc-950/70 rounded-xl border border-indigo-500/40 shadow-[0_0_20px_rgba(99,102,241,0.15)]">
                      <div className="flex items-center gap-2 mb-1.5">
                        <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
                        <span className="text-xs font-bold uppercase tracking-wider text-indigo-300">
                          AI Semantic Strategy
                        </span>
                      </div>
                      <p className="text-xs text-zinc-300 leading-relaxed">
                        {optPlan.global_reason}
                      </p>
                    </div>
                  )}

                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                    <div className="bg-zinc-900/80 p-3 rounded-xl border border-white/5">
                      <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">CRF</p>
                      <p className="text-lg font-mono font-bold text-emerald-400">{optPlan.crf || '26'}</p>
                    </div>
                    <div className="bg-zinc-900/80 p-3 rounded-xl border border-white/5">
                      <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Preset</p>
                      <p className="text-lg font-mono font-bold text-zinc-200">{optPlan.preset || 'faster'}</p>
                    </div>
                    <div className="bg-zinc-900/80 p-3 rounded-xl border border-white/5">
                      <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Tune</p>
                      <p className="text-lg font-mono font-bold text-indigo-400">{optPlan.tune || 'None'}</p>
                    </div>
                    <div className="bg-zinc-900/80 p-3 rounded-xl border border-white/5">
                      <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Codec</p>
                      <p className="text-lg font-mono font-bold text-zinc-200">{optPlan.target_video_codec || 'libx264'}</p>
                    </div>
                  </div>

                  {isLectureTopicsVisible(metadata) ? (
                    <div className="mt-4 pt-3 border-t border-white/5">
                      <p className="text-[10px] uppercase font-bold text-zinc-500 mb-2">Detected Lecture Topics ({metadata.topics.length}):</p>
                      <div className="flex flex-wrap gap-2">
                        {metadata.topics.map((t, i) => (
                          <span key={i} className="text-xs bg-zinc-900 px-3 py-1 rounded-lg text-zinc-300 border border-white/5 flex items-center gap-1.5">
                            <span className="text-indigo-400 font-bold">{t.topic_id || i + 1}.</span>
                            <span>{t.title}</span>
                            <span className="text-[10px] text-zinc-500 font-mono">({t.start_formatted || `${Math.round(t.start_time)}s`} - {t.end_formatted || `${Math.round(t.end_time)}s`})</span>
                          </span>
                        ))}
                      </div>
                    </div>
                  ) : (optPlan.chapters && optPlan.chapters.length > 0 && (
                    <div className="mt-4 pt-3 border-t border-white/5">
                      <p className="text-[10px] uppercase font-bold text-zinc-500 mb-2">Chapters:</p>
                      <div className="flex flex-wrap gap-2">
                        {optPlan.chapters.map((ch, i) => (
                          <span key={i} className="text-xs bg-zinc-900 px-3 py-1 rounded-full text-zinc-300 border border-white/5">
                            {i + 1}. {ch}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </motion.div>
            )}

            {/* ---------------- SLIDE 5: Compressing Video ---------------- */}
            {activeSlide === 5 && (
              <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-md">
                <div className="bg-zinc-950/80 p-6 rounded-2xl border border-white/5 shadow-inner">
                  <div className="flex justify-between items-end mb-3">
                    <span className="text-[10px] font-bold uppercase tracking-widest text-indigo-400 bg-indigo-500/10 px-2 py-1 rounded">Progress</span>
                    <span className="text-3xl font-mono font-bold text-white tracking-tighter">{progress || 0}%</span>
                  </div>
                  <div className="w-full bg-zinc-900/80 rounded-full h-4 overflow-hidden border border-zinc-800 shadow-inner p-0.5">
                    <div
                      className="bg-gradient-to-r from-indigo-600 via-purple-500 to-indigo-400 h-full rounded-full transition-all duration-300 ease-out relative"
                      style={{ width: `${progress || 0}%` }}
                    >
                      <div className="absolute inset-0 bg-white/20 animate-pulse"></div>
                    </div>
                  </div>
                </div>
              </motion.div>
            )}

            {/* ---------------- SLIDE 6: Checking Quality ---------------- */}
            {activeSlide === 6 && (
              <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-xl space-y-4">
                <div className="bg-zinc-950/70 p-6 rounded-2xl border border-white/5 text-center">
                  <div className={`inline-flex p-3 rounded-2xl border mb-4 ${
                    metadata?.quality_check?.status === 'failed'
                      ? 'bg-red-500/10 text-red-400 border-red-500/20'
                      : 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                  }`}>
                    <ShieldCheck className="w-8 h-8" />
                  </div>
                  <h3 className="text-lg font-bold text-white mb-2">Integrity &amp; Quality Verification</h3>
                  <span className={`px-4 py-1.5 rounded-full text-xs font-bold border ${
                    metadata?.quality_check?.status === 'failed'
                      ? 'bg-red-500/20 text-red-400 border-red-500/30'
                      : metadata?.quality_check?.status === 'passed'
                        ? 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30'
                        : 'bg-indigo-500/20 text-indigo-300 border-indigo-500/30'
                  }`}>
                    {metadata?.quality_check?.status === 'failed'
                      ? 'Integrity: Failed'
                      : metadata?.quality_check?.status === 'passed'
                        ? 'Integrity: Passed'
                        : 'Integrity: Verifying...'}
                  </span>
                </div>
                {metadata?.quality_check?.result_validation && (
                  <MetricsValidationCard
                    validation={metadata.quality_check.result_validation}
                    fallbackMetrics={{
                      original_size_bytes: metadata?.compression_results?.original_size_bytes ?? null,
                      output_size_bytes: metadata?.compression_results?.compressed_size_bytes ?? null,
                      original_duration_s: metadata?.duration ?? null,
                      output_duration_s: metadata?.quality_check?.compressed_metadata?.duration ?? null,
                      output_resolution: metadata?.quality_check?.compressed_metadata?.resolution ?? null,
                      output_video_codec: metadata?.quality_check?.compressed_metadata?.video_codec?.toUpperCase() || null,
                    }}
                    title="Validation"
                    compact
                  />
                )}
              </motion.div>
            )}

            {/* ---------------- SLIDE 7: Ready to Download & Results ---------------- */}
            {activeSlide === 7 && (
              <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-xl">
                <div className="bg-zinc-950/80 p-6 rounded-2xl border border-emerald-500/30 shadow-[0_0_40px_rgba(16,185,129,0.15)] text-center relative overflow-hidden">
                  <div className="absolute top-0 left-0 w-full h-1 bg-gradient-to-r from-emerald-500 via-indigo-500 to-teal-500"></div>

                  <h3 className="text-2xl font-bold text-white mb-6">Compression Complete</h3>

                  {/* Summary tiles if stats available */}
                  {stats && (
                    <div className="grid grid-cols-3 gap-3 mb-6 text-center">
                      <div className="bg-zinc-900/80 p-3 rounded-xl border border-white/5">
                        <p className="text-[10px] uppercase font-bold text-zinc-500 mb-1">Original</p>
                        <p className="text-sm font-mono font-bold text-zinc-300">{stats.origStr}</p>
                      </div>
                      <div className="bg-emerald-950/30 p-3 rounded-xl border border-emerald-500/30">
                        <p className="text-[10px] uppercase font-bold text-emerald-400 mb-1">Compressed</p>
                        <p className="text-sm font-mono font-bold text-emerald-400">{stats.compStr}</p>
                      </div>
                      <div className="bg-indigo-950/30 p-3 rounded-xl border border-indigo-500/30">
                        <p className="text-[10px] uppercase font-bold text-indigo-400 mb-1">Space Saved</p>
                        <p className="text-sm font-mono font-bold text-indigo-300">{stats.savedStr}</p>
                      </div>
                    </div>
                  )}

                  {/* Action buttons */}
                  <div className="flex flex-col sm:flex-row items-center justify-center gap-3">
                    <a
                      href={`http://127.0.0.1:8000/api/videos/download/${jobId}`}
                      download
                      className="w-full sm:w-auto px-6 py-3 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-500 hover:from-emerald-400 hover:to-teal-400 text-black font-bold text-xs flex items-center justify-center gap-2 shadow-lg shadow-emerald-500/20 transition-all hover:scale-105"
                    >
                      <Download className="w-4 h-4" />
                      Download Compressed Video
                    </a>

                    {onOpenChat && (
                      <button
                        onClick={onOpenChat}
                        className="w-full sm:w-auto px-5 py-3 rounded-xl bg-purple-600/20 hover:bg-purple-600/30 text-purple-300 border border-purple-500/30 font-bold text-xs flex items-center justify-center gap-2 transition-all hover:scale-105"
                      >
                        <Sparkles className="w-4 h-4 text-purple-400" />
                        Ask Questions (Video AI Chat)
                      </button>
                    )}
                  </div>
                </div>
              </motion.div>
            )}

            {/* Slide Navigation Buttons Footer */}
            <div className="flex items-center justify-between w-full max-w-xl mt-8 pt-4 border-t border-white/5">
              <button
                onClick={() => goToSlide(activeSlide - 1)}
                disabled={activeSlide <= 1}
                className="flex items-center gap-1.5 text-xs font-semibold text-zinc-400 hover:text-white disabled:opacity-30 disabled:hover:text-zinc-400 transition-colors"
              >
                <ChevronLeft className="w-4 h-4" />
                Previous Stage
              </button>

              <span className="text-[11px] font-mono text-zinc-500">
                Stage {activeSlide} of 7
              </span>

              <button
                onClick={() => goToSlide(activeSlide + 1)}
                disabled={activeSlide >= 7}
                className="flex items-center gap-1.5 text-xs font-semibold text-zinc-400 hover:text-white disabled:opacity-30 disabled:hover:text-zinc-400 transition-colors"
              >
                Next Stage
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </motion.div>
        </AnimatePresence>
      </div>

      {/* Terminal Activity Log Footer */}
      <div className="bg-zinc-950/90 border-t border-white/5 p-4 flex items-center gap-3">
        <div className={`p-1.5 rounded-md ${isFailed ? 'bg-red-500/10' : 'bg-emerald-500/10'}`}>
          <Terminal className={`w-4 h-4 ${isFailed ? 'text-red-500' : 'text-emerald-500'}`} />
        </div>
        <div className="font-mono text-[11px] md:text-xs text-zinc-400 flex-1 flex items-center gap-2 overflow-hidden">
          <span className={`${isFailed ? 'text-red-500' : 'text-emerald-500'} font-bold`}>➜</span>
          <span className="truncate flex-1">{message || 'System initialized...'}</span>
          {!isFailed && currentStage < 7 && <span className="animate-pulse font-bold text-zinc-300">_</span>}
        </div>
      </div>
    </div>
  );
}