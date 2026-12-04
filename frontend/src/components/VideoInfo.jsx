import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Film, Clock, Monitor, Box, Type, Layers, Activity, BookOpen, Download, Scissors, ChevronRight, Play, X, Check, ArrowRight } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { formatSize, formatDuration, isLectureTopicsVisible } from '../utils/format';

export default function VideoInfo({ metadata, jobId, compact = false }) {
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [showCustomClip, setShowCustomClip] = useState(false);
  const [previewTopic, setPreviewTopic] = useState(null);

  if (!metadata) {
    return (
      <div className="glass-panel p-6 opacity-50">
        <h3 className="text-xl font-semibold mb-4 text-zinc-200">
          Video Details
        </h3>
        <p className="text-sm text-zinc-400">
          Waiting for video information...
        </p>
      </div>
    );
  }

  const scenesList = metadata.scene_analysis?.scenes || [];
  const totalScenesCount = scenesList.length > 0 ? scenesList.length : (metadata.scene_analysis?.total_scenes || 0);
  const normClass = (c) => String(c || '').trim().toLowerCase();
  const criticalScenesCount = scenesList.length > 0
    ? scenesList.filter(s => normClass(s.classification) === 'critical_preservation' || normClass(s.classification) === 'critical').length
    : (metadata.scene_analysis?.critical_scenes || 0);
  const importantScenesCount = scenesList.length > 0
    ? scenesList.filter(s => normClass(s.classification) === 'important').length
    : (metadata.scene_analysis?.important_only_scenes ?? Math.max(0, (metadata.scene_analysis?.important_scenes || 0) - criticalScenesCount));
  const normalScenesCount = scenesList.length > 0
    ? scenesList.filter(s => normClass(s.classification) !== 'critical_preservation' && normClass(s.classification) !== 'critical' && normClass(s.classification) !== 'important').length
    : Math.max(0, totalScenesCount - criticalScenesCount - importantScenesCount);

  return (
    <motion.div
      initial={{ opacity: 0, x: 20 }}
      animate={{ opacity: 1, x: 0 }}
      className={`glass-panel relative overflow-hidden ${compact ? 'p-4' : 'p-8'}`}
    >
      <div className="absolute bottom-0 left-0 w-64 h-64 bg-purple-500/10 rounded-full blur-3xl -ml-32 -mb-32 pointer-events-none"></div>

      <h3 className={`font-extrabold text-transparent bg-clip-text bg-gradient-to-r from-white to-zinc-400 tracking-tight border-b border-white/5 relative z-10 flex items-center gap-2.5 ${compact ? 'text-base mb-3 pb-2' : 'text-2xl mb-8 pb-4 gap-3'}`}>
        <Film className={`${compact ? 'w-4 h-4' : 'w-6 h-6'} text-indigo-400`} />
        Video Details
      </h3>

      <div className={`relative z-10 ${compact ? 'grid grid-cols-2 gap-2' : 'space-y-6'}`}>

        {/* Filename */}
        <div className={`flex items-start bg-zinc-900/40 rounded-xl border border-white/5 hover:border-indigo-500/30 transition-all duration-300 shadow-sm ${compact ? 'p-2.5 col-span-2' : 'p-4 hover:scale-[1.02] hover:bg-zinc-900/60'}`}>
          <div className={`bg-indigo-500/20 rounded-lg shadow-[inset_0_0_10px_rgba(99,102,241,0.2)] ${compact ? 'p-1.5 mr-2.5' : 'p-2 mr-4'}`}>
            <Type className={`${compact ? 'w-3.5 h-3.5' : 'w-5 h-5'} text-indigo-400`} />
          </div>
          <div className="overflow-hidden flex-1">
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              Filename
            </p>
            <p className={`${compact ? 'text-xs' : 'text-base'} text-zinc-200 truncate font-medium`}>
              {metadata.filename}
            </p>
          </div>
        </div>

        {/* File Size */}
        <div className={`flex items-start bg-zinc-900/40 rounded-xl border border-white/5 hover:border-indigo-500/30 transition-all duration-300 shadow-sm ${compact ? 'p-2.5' : 'p-4 hover:scale-[1.02] hover:bg-zinc-900/60'}`}>
          <div className={`bg-indigo-500/20 rounded-lg shadow-[inset_0_0_10px_rgba(99,102,241,0.2)] ${compact ? 'p-1.5 mr-2.5' : 'p-2 mr-4'}`}>
            <Box className={`${compact ? 'w-3.5 h-3.5' : 'w-5 h-5'} text-indigo-400`} />
          </div>
          <div className="min-w-0">
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              File Size
            </p>
            <p className={`${compact ? 'text-xs' : 'text-base'} text-zinc-200 font-medium font-mono`}>
              {formatSize(metadata.size_bytes)}
            </p>
          </div>
        </div>

        {/* Codec / FPS */}
        <div className={`flex items-start bg-zinc-900/40 rounded-xl border border-white/5 hover:border-indigo-500/30 transition-all duration-300 shadow-sm ${compact ? 'p-2.5' : 'p-4 hover:scale-[1.02] hover:bg-zinc-900/60'}`}>
          <div className={`bg-indigo-500/20 rounded-lg shadow-[inset_0_0_10px_rgba(99,102,241,0.2)] ${compact ? 'p-1.5 mr-2.5' : 'p-2 mr-4'}`}>
            <Film className={`${compact ? 'w-3.5 h-3.5' : 'w-5 h-5'} text-indigo-400`} />
          </div>
          <div className="min-w-0">
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              Codec / FPS
            </p>
            <p className={`${compact ? 'text-xs' : 'text-base'} text-zinc-200 uppercase font-medium truncate`}>
              {metadata.video_codec} • {metadata.fps} FPS
            </p>
          </div>
        </div>

        {/* Duration & Resolution Grid */}
        <div className={compact ? 'col-span-2 grid grid-cols-2 gap-2' : 'grid grid-cols-2 gap-4'}>
          <div className={`bg-zinc-900/40 rounded-xl border border-white/5 hover:border-indigo-500/30 transition-all duration-300 shadow-sm ${compact ? 'p-2.5 flex items-center gap-2.5' : 'p-4 hover:scale-[1.02] hover:bg-zinc-900/60'}`}>
            <Clock className={`${compact ? 'w-3.5 h-3.5 shrink-0' : 'w-5 h-5 mb-2'} text-indigo-400 opacity-80`} />
            <div>
              <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
                Duration
              </p>
              <p className={`${compact ? 'text-xs' : 'text-base'} text-zinc-200 font-medium font-mono`}>
                {formatDuration(metadata.duration)}
              </p>
            </div>
          </div>

          <div className={`bg-zinc-900/40 rounded-xl border border-white/5 hover:border-indigo-500/30 transition-all duration-300 shadow-sm ${compact ? 'p-2.5 flex items-center gap-2.5' : 'p-4 hover:scale-[1.02] hover:bg-zinc-900/60'}`}>
            <Monitor className={`${compact ? 'w-3.5 h-3.5 shrink-0' : 'w-5 h-5 mb-2'} text-indigo-400 opacity-80`} />
            <div>
              <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
                Resolution
              </p>
              <p className={`${compact ? 'text-xs' : 'text-base'} text-zinc-200 font-medium font-mono`}>
                {metadata.resolution}
              </p>
            </div>
          </div>
        </div>

      </div>

      {/* Scene Analysis Summary */}
      {metadata.scene_analysis && (
        <div className={`${compact ? 'mt-3 pt-3' : 'mt-8 pt-8'} border-t border-zinc-800/50 relative z-10`}>
          <h4 className={`${compact ? 'text-xs mb-2.5' : 'text-base mb-6'} font-bold text-zinc-200 flex items-center tracking-tight`}>
            <div className="bg-purple-500/20 p-1 rounded-md mr-2">
              <Activity className="w-3.5 h-3.5 text-purple-400" />
            </div>
            Important Content Analysis
          </h4>

          <div className={`grid grid-cols-4 gap-2 ${compact ? 'mb-2.5' : 'mb-6'}`}>
            <div className={`bg-zinc-900/60 rounded-xl border border-white/5 text-center shadow-inner ${compact ? 'p-2' : 'p-3'}`}>
              <p className="text-[9px] font-bold text-zinc-500 uppercase tracking-widest mb-0.5">Total</p>
              <p className={`${compact ? 'text-base' : 'text-xl'} font-bold text-zinc-200`}>{totalScenesCount}</p>
            </div>
            <div className={`bg-teal-900/15 rounded-xl border border-teal-500/25 text-center shadow-inner ${compact ? 'p-2' : 'p-3'}`}>
              <p className="text-[9px] font-bold text-teal-400 uppercase tracking-widest mb-0.5">Critical</p>
              <p className={`${compact ? 'text-base' : 'text-xl'} font-bold text-teal-300`}>{criticalScenesCount}</p>
            </div>
            <div className={`bg-emerald-900/10 rounded-xl border border-emerald-500/20 text-center shadow-inner ${compact ? 'p-2' : 'p-3'}`}>
              <p className="text-[9px] font-bold text-emerald-500/80 uppercase tracking-widest mb-0.5">Important</p>
              <p className={`${compact ? 'text-base' : 'text-xl'} font-bold text-emerald-400`}>{importantScenesCount}</p>
            </div>
            <div className={`bg-zinc-900/60 rounded-xl border border-white/5 text-center shadow-inner ${compact ? 'p-2' : 'p-3'}`}>
              <p className="text-[9px] font-bold text-zinc-500 uppercase tracking-widest mb-0.5">Normal</p>
              <p className={`${compact ? 'text-base' : 'text-xl'} font-bold text-zinc-400`}>{normalScenesCount}</p>
            </div>
          </div>

          {/* Scene List */}
          {scenesList.length > 0 && (
            <div className={`${compact ? 'space-y-1.5 mt-2 max-h-56' : 'space-y-3 mt-4 max-h-80'} overflow-y-auto pr-1 custom-scrollbar`}>
              {scenesList.map((scene, idx) => {
                const cls = normClass(scene.classification);
                const isCritical = cls === 'critical_preservation' || cls === 'critical';
                const isImportant = cls === 'important';
                const labelText = isCritical ? 'Critical' : isImportant ? 'Important' : 'Normal';
                const scoreFormatted = scene.importance_score != null ? Number(scene.importance_score).toFixed(2) : '0.00';
                return (
                  <div key={idx} className={`flex flex-wrap sm:flex-nowrap items-center justify-between gap-2 rounded-xl bg-zinc-900/40 border border-white/5 hover:border-purple-500/30 transition-colors duration-300 ${compact ? 'p-2' : 'p-3.5'}`}>
                    <div className="flex items-center gap-2.5 min-w-0 flex-1">
                      <div className={`${compact ? 'w-12 h-8' : 'w-16 h-10'} rounded-md overflow-hidden bg-zinc-800 flex-shrink-0 border border-white/10 relative`}>
                        <img
                          src={`http://127.0.0.1:8000/api/videos/frames/${jobId}/${scene.scene_number}`}
                          className="w-full h-full object-cover"
                          alt={`Scene ${scene.scene_number}`}
                          onError={(e) => { e.target.style.display = 'none'; }}
                        />
                      </div>
                      <div className="flex flex-col min-w-0">
                        <span className={`${compact ? 'text-xs' : 'text-sm'} text-zinc-200 font-medium truncate`}>Scene {scene.scene_number}</span>
                        <span className="text-[11px] text-zinc-500 font-mono whitespace-nowrap">{formatDuration(scene.start_time)} — {formatDuration(scene.end_time)}</span>
                      </div>
                    </div>
                    <div className="flex flex-col items-end shrink-0 min-w-[84px] ml-auto">
                      <span className={`text-[11px] font-black uppercase tracking-wider whitespace-nowrap ${isCritical
                          ? 'text-teal-300 drop-shadow-[0_0_12px_rgba(45,212,191,0.6)]'
                          : isImportant
                            ? 'text-emerald-400 drop-shadow-[0_0_12px_rgba(52,211,153,0.8)]'
                            : 'text-zinc-500'
                        }`}>
                        {labelText}
                      </span>
                      <span className="text-[10px] text-zinc-500 mt-0.5 uppercase tracking-wider whitespace-nowrap">
                        Score: <span className="font-mono text-zinc-300">{scoreFormatted}</span>
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Lecture Topic Segmentation Link to Dedicated Next Page */}
      {(() => {
        if (!isLectureTopicsVisible(metadata)) return null;
        const rawTopics = metadata?.topics || [];
        const fallbackChapters = metadata?.optimization_plan?.chapters || [];
        const count = rawTopics.length || fallbackChapters.length;

        if (count === 0) return null;

        return (
          <div className="mt-8 pt-8 border-t border-zinc-800/50 relative z-10">
            <div className="p-5 rounded-2xl bg-gradient-to-br from-indigo-950/60 via-purple-950/30 to-zinc-900/90 border border-indigo-500/30 shadow-xl relative overflow-hidden group">
              <div className="absolute top-0 right-0 w-32 h-32 bg-indigo-500/10 rounded-full blur-2xl group-hover:bg-indigo-500/20 transition-all pointer-events-none"></div>

              <div className="flex items-center justify-between mb-3 relative z-10">
                <span className="flex items-center gap-2 text-indigo-300 font-bold text-sm tracking-tight">
                  <BookOpen className="w-4 h-4 text-indigo-400" />
                  Lecture Topics
                </span>
                <span className="text-[11px] font-bold px-2.5 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
                  {count} Detected
                </span>
              </div>

              <p className="text-xs text-zinc-300 mb-4 leading-relaxed relative z-10">
                AI identified <strong>{count} {count === 1 ? 'topic' : 'topics'}</strong> with exact timestamps and individual clips. Open the dedicated full-screen page to preview and download:
              </p>

              {/* Quick glance list of topic titles */}
              <div className="space-y-1.5 mb-4 max-h-36 overflow-y-auto pr-1 custom-scrollbar text-[11px] relative z-10">
                {rawTopics.slice(0, 4).map((t, i) => (
                  <div key={i} className="flex items-center justify-between py-1.5 px-2.5 rounded-lg bg-zinc-900/70 text-zinc-300 border border-white/5">
                    <span className="truncate pr-2 font-medium">{i + 1}. {t.title}</span>
                    <span className="text-indigo-400 font-mono text-[10px] shrink-0">{t.start_formatted || formatDuration(t.start_time)}</span>
                  </div>
                ))}
                {rawTopics.length > 4 && (
                  <p className="text-[10px] text-zinc-400 text-center pt-1 font-medium">+ {rawTopics.length - 4} more topics</p>
                )}
              </div>

              <Link
                to={`/topics/${jobId}`}
                className="w-full inline-flex items-center justify-center gap-2 py-3 px-4 rounded-xl text-xs font-bold text-white bg-gradient-to-r from-indigo-600 via-indigo-500 to-purple-600 hover:from-indigo-500 hover:to-purple-500 shadow-lg shadow-indigo-600/30 hover:shadow-indigo-600/50 transition-all hover:scale-[1.02] active:scale-[0.98] relative z-10"
              >
                <span>Open Topics on Next Page</span>
                <ArrowRight className="w-4 h-4" />
              </Link>
            </div>
          </div>
        );
      })()}

    </motion.div>
  );
}