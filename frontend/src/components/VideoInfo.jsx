import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Film, Clock, Monitor, Box, Type, Layers, Activity, BookOpen, Download, Scissors, ChevronRight, Play, X, Check, ArrowRight } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

export default function VideoInfo({ metadata, jobId }) {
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

  // Convert bytes using decimal units:
  // 1 KB = 1,000 bytes
  // 1 MB = 1,000,000 bytes
  // 1 GB = 1,000,000,000 bytes
  const formatSize = (bytes) => {
    if (!bytes || bytes <= 0) return '0 B';

    const k = 1000;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];

    const i = Math.floor(Math.log(bytes) / Math.log(k));

    return (
      parseFloat((bytes / Math.pow(k, i)).toFixed(2)) +
      ' ' +
      sizes[i]
    );
  };

  const formatDuration = (seconds) => {
    if (!seconds || seconds < 0) return '0:00';

    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);

    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  return (
    <motion.div
      initial={{ opacity: 0, x: 20 }}
      animate={{ opacity: 1, x: 0 }}
      className="glass-panel p-8 relative overflow-hidden"
    >
      <div className="absolute bottom-0 left-0 w-64 h-64 bg-purple-500/10 rounded-full blur-3xl -ml-32 -mb-32 pointer-events-none"></div>

      <h3 className="text-2xl font-extrabold mb-8 text-transparent bg-clip-text bg-gradient-to-r from-white to-zinc-400 tracking-tight border-b border-white/5 pb-4 relative z-10 flex items-center gap-3">
        <Film className="w-6 h-6 text-indigo-400" />
        Video Details
      </h3>

      <div className="space-y-6 relative z-10">

        {/* Filename */}
        <div className="flex items-start bg-zinc-900/40 p-4 rounded-xl border border-white/5 hover:border-indigo-500/30 hover:scale-[1.02] hover:bg-zinc-900/60 transition-all duration-300 shadow-sm">
          <div className="bg-indigo-500/20 p-2 rounded-lg mr-4 shadow-[inset_0_0_10px_rgba(99,102,241,0.2)]">
            <Type className="w-5 h-5 text-indigo-400" />
          </div>
          <div className="overflow-hidden flex-1">
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              Filename
            </p>
            <p className="text-base text-zinc-200 truncate font-medium">
              {metadata.filename}
            </p>
          </div>
        </div>

        {/* File Size */}
        <div className="flex items-start bg-zinc-900/40 p-4 rounded-xl border border-white/5 hover:border-indigo-500/30 hover:scale-[1.02] hover:bg-zinc-900/60 transition-all duration-300 shadow-sm">
          <div className="bg-indigo-500/20 p-2 rounded-lg mr-4 shadow-[inset_0_0_10px_rgba(99,102,241,0.2)]">
            <Box className="w-5 h-5 text-indigo-400" />
          </div>
          <div>
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              File Size
            </p>
            <p className="text-base text-zinc-200 font-medium">
              {formatSize(metadata.size_bytes)}
            </p>
          </div>
        </div>

        {/* Duration & Resolution Grid */}
        <div className="grid grid-cols-2 gap-4">
          <div className="bg-zinc-900/40 p-4 rounded-xl border border-white/5 hover:border-indigo-500/30 hover:scale-[1.02] hover:bg-zinc-900/60 transition-all duration-300 shadow-sm">
            <Clock className="w-5 h-5 text-indigo-400 mb-2 opacity-80" />
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              Duration
            </p>
            <p className="text-base text-zinc-200 font-medium">
              {formatDuration(metadata.duration)}
            </p>
          </div>
          
          <div className="bg-zinc-900/40 p-4 rounded-xl border border-white/5 hover:border-indigo-500/30 hover:scale-[1.02] hover:bg-zinc-900/60 transition-all duration-300 shadow-sm">
            <Monitor className="w-5 h-5 text-indigo-400 mb-2 opacity-80" />
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              Resolution
            </p>
            <p className="text-base text-zinc-200 font-medium">
              {metadata.resolution}
            </p>
          </div>
        </div>

        {/* Codec / FPS */}
        <div className="flex items-start bg-zinc-900/40 p-4 rounded-xl border border-white/5 hover:border-indigo-500/30 hover:scale-[1.02] hover:bg-zinc-900/60 transition-all duration-300 shadow-sm">
          <div className="bg-indigo-500/20 p-2 rounded-lg mr-4 shadow-[inset_0_0_10px_rgba(99,102,241,0.2)]">
            <Film className="w-5 h-5 text-indigo-400" />
          </div>
          <div>
            <p className="text-[10px] text-zinc-500 font-bold uppercase tracking-widest mb-0.5">
              Codec / FPS
            </p>
            <p className="text-base text-zinc-200 uppercase font-medium">
              {metadata.video_codec} • {metadata.fps} FPS
            </p>
          </div>
        </div>

      </div>

      {/* Scene Analysis Summary */}
      {metadata.scene_analysis && (
        <div className="mt-8 pt-8 border-t border-zinc-800/50 relative z-10">
          <h4 className="text-base font-bold mb-6 text-zinc-200 flex items-center tracking-tight">
            <div className="bg-purple-500/20 p-1.5 rounded-md mr-3">
              <Activity className="w-4 h-4 text-purple-400" />
            </div>
            Important Content Analysis
          </h4>
          
          <div className="grid grid-cols-3 gap-3 mb-6">
            <div className="bg-zinc-900/60 p-4 rounded-xl border border-white/5 text-center shadow-inner">
              <p className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest mb-1">Total Scenes</p>
              <p className="text-2xl font-bold text-zinc-200">{metadata.scene_analysis.total_scenes}</p>
            </div>
            <div className="bg-emerald-900/10 p-4 rounded-xl border border-emerald-500/20 text-center shadow-inner">
              <p className="text-[10px] font-bold text-emerald-500/80 uppercase tracking-widest mb-1">Important</p>
              <p className="text-2xl font-bold text-emerald-400">{metadata.scene_analysis.important_scenes}</p>
            </div>
            <div className="bg-zinc-900/60 p-4 rounded-xl border border-white/5 text-center shadow-inner">
              <p className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest mb-1">Normal</p>
              <p className="text-2xl font-bold text-zinc-400">{metadata.scene_analysis.total_scenes - metadata.scene_analysis.important_scenes}</p>
            </div>
          </div>
          
          {/* Scene List */}
          {metadata.scene_analysis.scenes && metadata.scene_analysis.scenes.length > 0 && (
            <div className="space-y-3 mt-4 max-h-80 overflow-y-auto pr-2 custom-scrollbar">
              {metadata.scene_analysis.scenes.map((scene, idx) => (
                <div key={idx} className="flex items-center justify-between p-3.5 rounded-xl bg-zinc-900/40 border border-white/5 hover:border-purple-500/30 transition-colors duration-300">
                  <div className="flex items-center gap-3">
                    <div className="w-16 h-10 rounded-md overflow-hidden bg-zinc-800 flex-shrink-0 border border-white/10 relative">
                      <img 
                        src={`http://127.0.0.1:8000/api/videos/frames/${jobId}/${scene.scene_number}`} 
                        className="w-full h-full object-cover"
                        alt={`Scene ${scene.scene_number}`}
                        onError={(e) => { e.target.style.display = 'none'; }}
                      />
                    </div>
                    <div className="flex flex-col">
                      <span className="text-zinc-200 font-medium mb-0.5">Scene {scene.scene_number}</span>
                      <span className="text-xs text-zinc-500 font-mono">{formatDuration(scene.start_time)} — {formatDuration(scene.end_time)}</span>
                    </div>
                  </div>
                  <div className="flex flex-col items-end">
                    <span className={`text-sm font-black uppercase tracking-widest ${scene.classification === 'important' ? 'text-emerald-400 drop-shadow-[0_0_12px_rgba(52,211,153,0.8)]' : 'text-zinc-500'}`}>
                      {scene.classification === 'important' ? 'Important' : 'Normal'}
                    </span>
                    <span className="text-[10px] text-zinc-500 mt-1 uppercase tracking-wider">Score: <span className="font-mono text-zinc-400">{scene.importance_score}</span></span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      
      {/* Lecture Topic Segmentation Link to Dedicated Next Page */}
      {(() => {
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
                AI identified <strong>{count} topics</strong> with exact timestamps and individual clips. Open the dedicated full-screen page to preview and download:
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