import React, { useEffect, useState, useRef } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { getVideoStatus } from '../services/api';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  BookOpen, 
  Clock, 
  Download, 
  Play, 
  ArrowLeft, 
  Scissors, 
  Check, 
  Sparkles, 
  Copy, 
  Search, 
  Film, 
  Share2, 
  ExternalLink,
  ChevronRight,
  AlertCircle,
  RefreshCw,
  Video
} from 'lucide-react';

export default function LectureTopics() {
  const { jobId } = useParams();
  const navigate = useNavigate();

  const [jobData, setJobData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [activeTopic, setActiveTopic] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [copiedChapters, setCopiedChapters] = useState(false);
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [customPreviewing, setCustomPreviewing] = useState(false);

  const playerRef = useRef(null);

  useEffect(() => {
    let isMounted = true;

    const fetchJob = async () => {
      try {
        setLoading(true);
        const data = await getVideoStatus(jobId);
        if (!isMounted) return;
        setJobData(data);
        
        // Auto-select first topic if available
        const topics = data?.metadata?.topics || [];
        if (topics.length > 0) {
          setActiveTopic(topics[0]);
        }
      } catch (err) {
        if (!isMounted) return;
        console.error('Failed to load job topics:', err);
        setError('Failed to load lecture topics. ' + (err.response?.data?.detail || err.message));
      } finally {
        if (isMounted) setLoading(false);
      }
    };

    fetchJob();

    return () => {
      isMounted = false;
    };
  }, [jobId]);

  const formatDuration = (seconds) => {
    if (!seconds || seconds < 0) return '0:00';
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  const getTopicsList = () => {
    const rawTopics = jobData?.metadata?.topics || [];
    if (rawTopics.length > 0) return rawTopics;

    // Fallback if chapters exist in optimization plan
    const fallbackChapters = jobData?.metadata?.optimization_plan?.chapters || [];
    if (fallbackChapters.length > 0) {
      const totalDur = jobData?.metadata?.duration || 60;
      const step = totalDur / fallbackChapters.length;
      return fallbackChapters.map((ch, idx) => {
        const st = Math.round(idx * step);
        const et = Math.round((idx + 1) * step);
        return {
          topic_id: idx + 1,
          title: ch,
          start_time: st,
          end_time: et,
          start_formatted: formatDuration(st),
          end_formatted: formatDuration(et),
          duration_formatted: `${et - st}s`,
          summary: `Lecture section covering ${ch}.`,
          key_concepts: []
        };
      });
    }

    return [];
  };

  const allTopics = getTopicsList();

  const filteredTopics = allTopics.filter((t) => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    const titleMatch = (t.title || '').toLowerCase().includes(q);
    const summaryMatch = (t.summary || '').toLowerCase().includes(q);
    const conceptMatch = (t.key_concepts || []).some(k => k.toLowerCase().includes(q));
    return titleMatch || summaryMatch || conceptMatch;
  });

  const handleSelectTopic = (topic) => {
    setCustomPreviewing(false);
    setActiveTopic(topic);
    if (playerRef.current) {
      playerRef.current.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  };

  const copyChaptersToClipboard = () => {
    if (!allTopics || allTopics.length === 0) return;
    const text = allTopics
      .map(t => `${t.start_formatted || formatDuration(t.start_time)} - ${t.title}`)
      .join('\n');
    
    navigator.clipboard.writeText(text);
    setCopiedChapters(true);
    setTimeout(() => setCopiedChapters(false), 3000);
  };

  const activeStart = activeTopic ? Math.round(activeTopic.start_time) : 0;
  const activeEnd = activeTopic ? Math.round(activeTopic.end_time) : 0;
  const activePreviewUrl = activeTopic 
    ? `http://127.0.0.1:8000/api/videos/preview/segment/${jobId}?start_time=${activeTopic.start_time}&end_time=${activeTopic.end_time}`
    : null;
  const activeDownloadUrl = activeTopic 
    ? `http://127.0.0.1:8000/api/videos/download/segment/${jobId}?start_time=${activeTopic.start_time}&end_time=${activeTopic.end_time}&title=${encodeURIComponent(activeTopic.title)}`
    : null;

  const customDownloadUrl = `http://127.0.0.1:8000/api/videos/download/segment/${jobId}?start_time=${customStart || 0}&end_time=${customEnd || Math.round(jobData?.metadata?.duration || 30)}&title=custom_clip`;
  const customPreviewUrl = `http://127.0.0.1:8000/api/videos/preview/segment/${jobId}?start_time=${customStart || 0}&end_time=${customEnd || Math.round(jobData?.metadata?.duration || 30)}`;

  return (
    <motion.div
      initial={{ opacity: 0, y: 15 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -15 }}
      transition={{ duration: 0.3 }}
      className="py-6 w-full max-w-5xl mx-auto space-y-8"
    >
      {/* Top Breadcrumb & Action Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-white/10 pb-5">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate(`/processing/${jobId}`)}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-zinc-900/80 hover:bg-zinc-800 text-zinc-300 hover:text-white border border-white/10 text-sm font-medium transition-all shadow-sm hover:scale-105 active:scale-95"
          >
            <ArrowLeft className="w-4 h-4 text-indigo-400" />
            Back to Processing
          </button>
          <span className="text-zinc-600">/</span>
          <span className="text-sm text-zinc-400 font-medium">Dedicated Topics Page</span>
        </div>

        <div className="flex items-center gap-3 flex-wrap">
          <button
            onClick={copyChaptersToClipboard}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-zinc-900/80 hover:bg-zinc-800 text-zinc-300 hover:text-white border border-white/10 text-xs font-semibold transition-all hover:scale-105"
            title="Copy YouTube / study chapter timestamps"
          >
            {copiedChapters ? <Check className="w-4 h-4 text-emerald-400" /> : <Copy className="w-4 h-4 text-indigo-400" />}
            {copiedChapters ? 'Timestamps Copied!' : 'Copy Chapter Timestamps'}
          </button>
          
          <Link
            to={`/processing/${jobId}`}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300 border border-indigo-500/30 text-xs font-semibold transition-all hover:scale-105"
          >
            <Film className="w-4 h-4 text-indigo-400" />
            Full Video Details
          </Link>
        </div>
      </div>

      {/* Main Title & Hero Banner */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-indigo-950/60 via-purple-950/30 to-zinc-950/80 border border-indigo-500/20 p-6 md:p-8 backdrop-blur-xl shadow-2xl">
        <div className="absolute top-0 right-0 w-96 h-96 bg-indigo-500/10 rounded-full blur-3xl -mr-32 -mt-32 pointer-events-none"></div>

        <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3 flex-wrap">
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 text-xs font-bold uppercase tracking-wider">
                <BookOpen className="w-3.5 h-3.5" />
                Lecture Topic Studio
              </span>
              <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full bg-purple-500/20 text-purple-300 border border-purple-500/30 text-xs font-bold">
                {allTopics.length} {allTopics.length === 1 ? 'Topic' : 'Topics'} Detected
              </span>
            </div>

            <h1 className="text-3xl md:text-4xl font-extrabold text-transparent bg-clip-text bg-gradient-to-r from-white via-indigo-200 to-purple-200 tracking-tight">
              Lecture Topics & Segment Downloads
            </h1>

            {jobData?.metadata?.filename && (
              <p className="text-xs text-zinc-400 font-mono flex items-center gap-2 pt-1">
                <Video className="w-3.5 h-3.5 text-indigo-400" />
                Source: <span className="text-zinc-200 font-semibold">{jobData.metadata.filename}</span>
                {jobData.metadata.duration && (
                  <span className="text-zinc-500">({formatDuration(jobData.metadata.duration)})</span>
                )}
              </p>
            )}
          </div>

          <div className="bg-zinc-950/70 border border-white/10 p-4 rounded-2xl md:w-72 shrink-0 space-y-2 shadow-inner">
            <div className="flex items-center gap-2 text-emerald-400 text-xs font-bold">
              <Check className="w-4 h-4 shrink-0" />
              <span>Universal Laptop Compatibility</span>
            </div>
            <p className="text-[11px] text-zinc-400 leading-snug">
              Every topic clip is encoded with standard H.264 Main Profile + 44.1kHz stereo AAC. Guaranteed to open directly in Windows Media Player, Films & TV, QuickTime, and mobile without errors.
            </p>
          </div>
        </div>
      </div>

      {/* Loading & Error States */}
      {loading && (
        <div className="p-12 text-center bg-zinc-900/40 border border-white/5 rounded-2xl flex flex-col items-center justify-center gap-3">
          <RefreshCw className="w-8 h-8 text-indigo-400 animate-spin" />
          <p className="text-sm text-zinc-400 font-medium">Loading lecture topics...</p>
        </div>
      )}

      {error && (
        <div className="p-6 bg-red-950/30 border border-red-500/30 rounded-2xl flex items-center justify-between text-red-300">
          <div className="flex items-center gap-3">
            <AlertCircle className="w-5 h-5 text-red-400 shrink-0" />
            <span>{error}</span>
          </div>
          <button
            onClick={() => window.location.reload()}
            className="px-3 py-1.5 rounded-lg bg-red-500/20 hover:bg-red-500/30 text-xs font-bold text-red-200 transition-colors"
          >
            Retry
          </button>
        </div>
      )}

      {!loading && allTopics.length === 0 && (
        <div className="p-12 text-center bg-zinc-900/40 border border-white/5 rounded-2xl space-y-3">
          <BookOpen className="w-12 h-12 text-zinc-600 mx-auto" />
          <h3 className="text-lg font-bold text-zinc-300">No Lecture Topics Detected Yet</h3>
          <p className="text-sm text-zinc-500 max-w-md mx-auto">
            Topic segmentation completes during the AI analysis stage. If the video is still processing, please wait a moment and refresh.
          </p>
          <button
            onClick={() => navigate(`/processing/${jobId}`)}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold transition-all"
          >
            View Pipeline Progress
          </button>
        </div>
      )}

      {/* Active Interactive Player Section (Theater Mode) */}
      {!loading && (activeTopic || customPreviewing) && (
        <div 
          ref={playerRef}
          className="rounded-3xl bg-zinc-950/90 border border-indigo-500/30 p-6 shadow-2xl backdrop-blur-xl relative overflow-hidden"
        >
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-4 pb-4 border-b border-white/10">
            <div>
              <div className="flex items-center gap-2.5 mb-1.5">
                <span className="px-2.5 py-0.5 rounded-md bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 text-xs font-bold">
                  {customPreviewing ? 'Custom Time Range' : `Playing Topic ${activeTopic?.topic_id || 1}`}
                </span>
                <span className="text-xs font-mono text-zinc-400 flex items-center gap-1.5 bg-zinc-900 px-2.5 py-0.5 rounded border border-white/5">
                  <Clock className="w-3.5 h-3.5 text-indigo-400" />
                  {customPreviewing 
                    ? `${formatDuration(customStart || 0)} — ${formatDuration(customEnd || 30)} (${customStart || 0}s to ${customEnd || 30}s)`
                    : `${activeTopic?.start_formatted || formatDuration(activeTopic?.start_time)} — ${activeTopic?.end_formatted || formatDuration(activeTopic?.end_time)} (${activeStart}s to ${activeEnd}s)`
                  }
                </span>
                <span className="text-xs text-zinc-500">
                  Duration: <strong className="text-zinc-300">{customPreviewing ? `${(customEnd || 30) - (customStart || 0)}s` : activeTopic?.duration_formatted}</strong>
                </span>
              </div>
              <h3 className="text-xl font-bold text-white tracking-tight">
                {customPreviewing ? 'Custom Clip Preview' : activeTopic?.title}
              </h3>
            </div>

            <div className="flex items-center gap-3">
              <a
                href={customPreviewing ? customDownloadUrl : activeDownloadUrl}
                download
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-sm font-bold bg-indigo-600 hover:bg-indigo-500 text-white shadow-lg shadow-indigo-600/30 hover:shadow-indigo-600/50 transition-all hover:scale-105 active:scale-95"
              >
                <Download className="w-4 h-4" />
                Download This Clip (MP4)
              </a>
            </div>
          </div>

          {/* Video Container */}
          <div className="relative rounded-2xl overflow-hidden bg-black aspect-video border border-white/10 shadow-2xl flex items-center justify-center">
            <video
              key={customPreviewing ? customPreviewUrl : activePreviewUrl}
              src={customPreviewing ? customPreviewUrl : activePreviewUrl}
              controls
              autoPlay
              className="w-full h-full object-contain"
            />
          </div>

          {activeTopic?.summary && !customPreviewing && (
            <div className="mt-4 p-4 rounded-xl bg-zinc-900/60 border border-white/5">
              <p className="text-xs text-zinc-400 font-semibold uppercase tracking-wider mb-1">Topic Summary</p>
              <p className="text-sm text-zinc-200 leading-relaxed">{activeTopic.summary}</p>
              {activeTopic.key_concepts && activeTopic.key_concepts.length > 0 && (
                <div className="flex flex-wrap gap-2 mt-3 pt-3 border-t border-white/5">
                  {activeTopic.key_concepts.map((kc, i) => (
                    <span key={i} className="text-xs px-2.5 py-0.5 rounded-md bg-purple-500/10 text-purple-300 border border-purple-500/20 font-medium">
                      #{kc}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Topics List Header & Search Filter */}
      {!loading && allTopics.length > 0 && (
        <div className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h2 className="text-2xl font-bold text-white flex items-center gap-2.5">
                <span>All Detected Topics</span>
                <span className="text-sm font-normal text-zinc-400">({allTopics.length} total)</span>
              </h2>
              <p className="text-xs text-zinc-400">Select any topic to watch the segment in the player or download the clean MP4 cut.</p>
            </div>

            {/* Search Input */}
            <div className="relative w-full sm:w-72">
              <Search className="w-4 h-4 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                placeholder="Search topics, keywords..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full pl-9 pr-4 py-2 rounded-xl bg-zinc-900/80 border border-white/10 text-xs text-zinc-200 placeholder-zinc-500 focus:outline-none focus:border-indigo-500 transition-colors"
              />
              {searchQuery && (
                <button
                  onClick={() => setSearchQuery('')}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-zinc-400 hover:text-white"
                >
                  ✕
                </button>
              )}
            </div>
          </div>

          {/* Full-Width Grid of Spacious Topic Cards */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {filteredTopics.map((topic, idx) => {
              const isSelected = activeTopic?.topic_id === topic.topic_id && !customPreviewing;
              const startSec = Math.round(topic.start_time);
              const endSec = Math.round(topic.end_time);
              const downloadUrl = `http://127.0.0.1:8000/api/videos/download/segment/${jobId}?start_time=${topic.start_time}&end_time=${topic.end_time}&title=${encodeURIComponent(topic.title)}`;

              return (
                <motion.div
                  key={idx}
                  whileHover={{ y: -3 }}
                  transition={{ duration: 0.2 }}
                  className={`p-6 rounded-2xl transition-all duration-300 flex flex-col justify-between border relative overflow-hidden ${
                    isSelected 
                      ? 'bg-zinc-900/95 border-indigo-500/70 shadow-[0_0_30px_rgba(99,102,241,0.25)] ring-1 ring-indigo-500/50' 
                      : 'bg-zinc-900/60 border-white/10 hover:border-indigo-500/40 hover:bg-zinc-900/80'
                  }`}
                >
                  {isSelected && (
                    <div className="absolute top-0 right-0 w-32 h-32 bg-indigo-500/10 rounded-full blur-2xl pointer-events-none"></div>
                  )}

                  <div>
                    {/* Header Row: Badge & Timestamps */}
                    <div className="flex items-start justify-between gap-3 mb-3">
                      <div className="flex items-center gap-3">
                        <span className={`w-8 h-8 rounded-xl font-extrabold text-sm flex items-center justify-center shrink-0 border ${
                          isSelected 
                            ? 'bg-indigo-600 text-white border-indigo-400 shadow-lg shadow-indigo-600/40' 
                            : 'bg-zinc-800 text-indigo-300 border-white/10'
                        }`}>
                          {topic.topic_id || idx + 1}
                        </span>
                        <div>
                          <span className="text-[10px] uppercase font-bold tracking-widest text-indigo-400">
                            Topic {topic.topic_id || idx + 1}
                          </span>
                          <h3 className="text-base font-bold text-white leading-tight line-clamp-1">
                            {topic.title}
                          </h3>
                        </div>
                      </div>

                      {isSelected && (
                        <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 uppercase tracking-wider shrink-0">
                          Now Playing
                        </span>
                      )}
                    </div>

                    {/* Timestamp Pill: Exact Seconds */}
                    <div className="flex items-center gap-2 mb-3">
                      <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-zinc-950/80 border border-white/5 text-xs font-mono text-indigo-300 shadow-inner">
                        <Clock className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
                        <span className="font-semibold">{topic.start_formatted || formatDuration(topic.start_time)} — {topic.end_formatted || formatDuration(topic.end_time)}</span>
                        <span className="text-zinc-500 text-[11px]">({startSec}s to {endSec}s)</span>
                      </div>
                      <span className="text-xs text-zinc-400">
                        • {topic.duration_formatted || `${endSec - startSec}s`}
                      </span>
                    </div>

                    {/* Summary */}
                    {topic.summary && (
                      <p className="text-xs text-zinc-300 mb-4 leading-relaxed line-clamp-3">
                        {topic.summary}
                      </p>
                    )}

                    {/* Key Concepts */}
                    {topic.key_concepts && topic.key_concepts.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 mb-5">
                        {topic.key_concepts.map((kc, kIdx) => (
                          <span key={kIdx} className="text-[11px] px-2.5 py-0.5 rounded-md bg-purple-500/10 text-purple-300 border border-purple-500/20 font-medium">
                            #{kc}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Actions Bar */}
                  <div className="pt-4 border-t border-white/5 flex items-center justify-between gap-3 mt-2">
                    <button
                      type="button"
                      onClick={() => handleSelectTopic(topic)}
                      className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold transition-all hover:scale-105 active:scale-95 ${
                        isSelected 
                          ? 'bg-zinc-800 text-white border border-white/20' 
                          : 'bg-zinc-800/80 hover:bg-zinc-700 text-zinc-200 border border-white/10'
                      }`}
                    >
                      <Play className="w-3.5 h-3.5 text-indigo-400 fill-indigo-400" />
                      {isSelected ? 'Loaded in Player' : 'Play Clip'}
                    </button>

                    <a
                      href={downloadUrl}
                      download
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold bg-indigo-600 hover:bg-indigo-500 text-white shadow-md shadow-indigo-600/30 transition-all hover:scale-105 active:scale-95"
                    >
                      <Download className="w-3.5 h-3.5" />
                      Download Clip
                    </a>
                  </div>
                </motion.div>
              );
            })}
          </div>

          {filteredTopics.length === 0 && (
            <div className="p-8 text-center bg-zinc-900/40 border border-white/5 rounded-2xl">
              <p className="text-sm text-zinc-400">No topics match your search &quot;{searchQuery}&quot;</p>
              <button
                onClick={() => setSearchQuery('')}
                className="mt-2 text-xs text-indigo-400 hover:underline font-semibold"
              >
                Clear Search
              </button>
            </div>
          )}
        </div>
      )}

      {/* Custom Range Clipper Section */}
      {!loading && (
        <div className="rounded-2xl bg-zinc-950/70 border border-white/10 p-6 space-y-4">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2.5">
              <div className="bg-purple-500/20 p-2 rounded-lg text-purple-400">
                <Scissors className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-white">Custom Seconds Clipper</h3>
                <p className="text-xs text-zinc-400">Need a specific segment not covered in topics? Enter any start and end second.</p>
              </div>
            </div>

            <span className="text-xs font-mono text-zinc-500 bg-zinc-900 px-3 py-1 rounded-lg border border-white/5">
              Max video duration: {formatDuration(jobData?.metadata?.duration || 0)} ({Math.round(jobData?.metadata?.duration || 0)}s)
            </span>
          </div>

          <div className="flex flex-wrap items-end gap-4 pt-2">
            <div>
              <label className="block text-zinc-400 text-xs font-bold uppercase tracking-wider mb-1.5">
                Start Second
              </label>
              <div className="relative">
                <input
                  type="number"
                  min="0"
                  max={jobData?.metadata?.duration || 9999}
                  placeholder="0"
                  value={customStart}
                  onChange={(e) => setCustomStart(e.target.value)}
                  className="w-32 bg-zinc-900 border border-white/10 rounded-xl px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-indigo-500"
                />
                <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-zinc-500 font-mono">sec</span>
              </div>
            </div>

            <div>
              <label className="block text-zinc-400 text-xs font-bold uppercase tracking-wider mb-1.5">
                End Second
              </label>
              <div className="relative">
                <input
                  type="number"
                  min="1"
                  max={jobData?.metadata?.duration || 9999}
                  placeholder={Math.round(jobData?.metadata?.duration || 60)}
                  value={customEnd}
                  onChange={(e) => setCustomEnd(e.target.value)}
                  className="w-32 bg-zinc-900 border border-white/10 rounded-xl px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:border-indigo-500"
                />
                <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-zinc-500 font-mono">sec</span>
              </div>
            </div>

            <button
              type="button"
              onClick={() => {
                setCustomPreviewing(true);
                if (playerRef.current) {
                  playerRef.current.scrollIntoView({ behavior: 'smooth', block: 'center' });
                }
              }}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-semibold bg-zinc-800 hover:bg-zinc-700 text-zinc-200 border border-white/10 transition-all hover:scale-105 active:scale-95"
            >
              <Play className="w-3.5 h-3.5 text-purple-400 fill-purple-400" />
              Preview Range
            </button>

            <a
              href={customDownloadUrl}
              download
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-xs font-bold bg-purple-600 hover:bg-purple-500 text-white shadow-md shadow-purple-600/30 transition-all hover:scale-105 active:scale-95"
            >
              <Download className="w-4 h-4" />
              Download Custom Range Clip
            </a>
          </div>
        </div>
      )}
    </motion.div>
  );
}
