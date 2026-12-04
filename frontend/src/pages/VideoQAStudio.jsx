import React, { useState, useEffect, useRef } from 'react';
import { useSearchParams, useNavigate, Link } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Upload, Sparkles, Send, Bot, User, Loader2, Video as VideoIcon,
  Key, CheckCircle2, AlertTriangle, ExternalLink, RefreshCw, Copy, Check,
  Clock, Shield, Cpu, Play, ChevronRight, HelpCircle, Layers, ArrowLeft
} from 'lucide-react';
import {
  uploadQAVideo, importQAVideoFromUrl, askVideoQA,
  getQAConfig, saveQANvidiaKey, getQASessions, getJobs, getQASessionDetails
} from '../services/api';

const NVIDIA_MODELS = [
  {
    id: "nvidia/nemotron-3.5-super-vl-120b-a12b",
    name: "Nemotron 3.5 Super VL 120B",
    badge: "Flagship Vision",
    description: "Deep visual & educational reasoning over multi-frame montages."
  },
  {
    id: "nvidia/nemotron-3.5-bolt-e4b",
    name: "Nemotron 3.5 Bolt E4B",
    badge: "Recommended (Fast)",
    description: "Low-latency multimodal perception, fast turnaround for video Q&A."
  },
  {
    id: "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    name: "Nemotron 3 Nano Omni 30B",
    badge: "Balanced Omni",
    description: "Multimodal reasoning model balanced for visual and technical queries."
  }
];

const SUGGESTED_PROMPTS = [
  "Explain the core concepts, theories, and algorithms taught in this video",
  "Break down the formulas, equations, and notes on the whiteboard / slides",
  "Provide a step-by-step conceptual tutorial based on this video",
  "Summarize the key ideas, principles, and practical takeaways",
  "List the key scenes with timestamps and explain what is taught in each"
];

export default function VideoQAStudio() {
  // Session & Video state
  const [session, setSession] = useState(null);
  const [videoUrl, setVideoUrl] = useState('');
  const [urlInput, setUrlInput] = useState('');
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadError, setUploadError] = useState('');

  // Chat state
  const [messages, setMessages] = useState([]);
  const [inputMessage, setInputMessage] = useState('');
  const [isAsking, setIsAsking] = useState(false);
  const [copiedId, setCopiedId] = useState(null);

  // Model & Key state
  const [selectedModel, setSelectedModel] = useState('nvidia/nemotron-3.5-super-vl-120b-a12b');
  const [apiKey, setApiKey] = useState(() => localStorage.getItem('nvidia_api_key') || '');
  const [serverHasKey, setServerHasKey] = useState(false);
  const [maskedServerKey, setMaskedServerKey] = useState('');
  const [isKeyModalOpen, setIsKeyModalOpen] = useState(false);
  const [keyInput, setKeyInput] = useState('');
  const [keySaveStatus, setKeySaveStatus] = useState({ loading: false, message: '', error: false });

  // Past library videos
  const [pastSessions, setPastSessions] = useState([]);
  const [libraryJobs, setLibraryJobs] = useState([]);
  const [isLoadingLibrary, setIsLoadingLibrary] = useState(false);

  // Router hooks
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  // Video player ref
  const videoRef = useRef(null);
  const chatEndRef = useRef(null);
  const fileInputRef = useRef(null);

  useEffect(() => {
    checkConfig();
    fetchLibrary();
  }, []);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isAsking]);

  const checkConfig = async () => {
    try {
      const config = await getQAConfig();
      setServerHasKey(config.has_nvidia_key);
      setMaskedServerKey(config.masked_key || '');
      if (config.default_model) {
        setSelectedModel(config.default_model);
      }
    } catch (e) {
      console.warn("Could not fetch server QA config:", e);
    }
  };

  const fetchLibrary = async () => {
    setIsLoadingLibrary(true);
    try {
      const [sessionsRes, jobsRes] = await Promise.allSettled([
        getQASessions(),
        getJobs()
      ]);
      if (sessionsRes.status === 'fulfilled' && sessionsRes.value?.sessions) {
        setPastSessions(sessionsRes.value.sessions);
      }
      if (jobsRes.status === 'fulfilled' && jobsRes.value) {
        // Collect all uploaded videos in the project
        const uploadedJobs = jobsRes.value.filter(j => j.status === 'completed' || j.status === 'processing');
        setLibraryJobs(uploadedJobs);

        // Automatically load the uploading/uploaded video for this Q&A session!
        if (uploadedJobs.length > 0) {
          const requestedJobId = searchParams.get('jobId') || localStorage.getItem('current_job_id');
          const target = (requestedJobId && uploadedJobs.find(j => j.job_id === requestedJobId)) || uploadedJobs[0];
          handleSelectJob(target);
        }
      }
    } catch (e) {
      console.warn("Could not fetch library:", e);
    } finally {
      setIsLoadingLibrary(false);
    }
  };

  const handleFileUpload = async (file) => {
    if (!file) return;
    setIsUploading(true);
    setUploadProgress(0);
    setUploadError('');

    try {
      const data = await uploadQAVideo(file, (evt) => {
        if (evt.total) {
          setUploadProgress(Math.round((evt.loaded * 100) / evt.total));
        }
      });

      setSession(data);
      setVideoUrl(`http://localhost:8000${data.video_url}`);
      setMessages([
        {
          id: 'welcome',
          role: 'assistant',
          content: `**Video loaded successfully!** (${data.filename}, ${data.duration_formatted}, ${data.resolution})\n\nI have extracted **${data.frames?.length || 0} representative frames** across the video timeline. Using **${selectedModel}**, ask me anything about the content, scene progression, or visual details.`
        }
      ]);
    } catch (err) {
      setUploadError(err.response?.data?.detail || err.message || "Failed to upload and analyze video.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleUrlSubmit = async (e) => {
    e.preventDefault();
    if (!urlInput.trim()) return;
    setIsUploading(true);
    setUploadError('');

    try {
      const data = await importQAVideoFromUrl(urlInput.trim());
      setSession(data);
      setVideoUrl(`http://localhost:8000${data.video_url}`);
      setMessages([
        {
          id: 'welcome',
          role: 'assistant',
          content: `**Video downloaded and processed!** (${data.filename}, ${data.duration_formatted}, ${data.resolution})\n\nI have extracted **${data.frames?.length || 0} frames** across the video timeline. Using **${selectedModel}**, what would you like to know about this video?`
        }
      ]);
      setUrlInput('');
    } catch (err) {
      setUploadError(err.response?.data?.detail || err.message || "Failed to download and process video URL.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleSelectJob = (job) => {
    if (!job) return;

    const rawFrames = job.metadata?.scene_analysis?.representative_frames || [];
    const jobFrames = rawFrames.map((fp, i) => {
      const filename = fp.replace(/\\/g, '/').split('/').pop();
      return {
        index: i,
        filename,
        timestamp: i * 5,
        timestamp_formatted: `00:${(i * 5).toString().padStart(2, '0')}`,
        url: `/api/video-qa/frame/${job.job_id}/${filename}`
      };
    });

    const jobSession = {
      session_id: job.job_id,
      filename: job.metadata?.filename || `Video #${job.job_id.slice(0, 8)}`,
      duration: job.metadata?.duration || 0,
      duration_formatted: job.metadata?.duration ? `${Math.floor(job.metadata.duration / 60)}:${Math.floor(job.metadata.duration % 60).toString().padStart(2, '0')}` : '00:00',
      resolution: job.metadata?.resolution || '1080p',
      fps: job.metadata?.fps || 30,
      video_url: `/api/video-qa/video/${job.job_id}`,
      frames: jobFrames
    };

    setSession(jobSession);
    setVideoUrl(`http://localhost:8000/api/video-qa/video/${job.job_id}`);
    localStorage.setItem('current_job_id', job.job_id);
    setSearchParams({ jobId: job.job_id });

    // Fetch full session details from backend to ensure all extracted timeline frames are loaded
    getQASessionDetails(job.job_id).then(details => {
      if (details && details.frames && details.frames.length > 0) {
        setSession(prev => ({
          ...prev,
          frames: details.frames,
          duration: details.duration || prev.duration,
          duration_formatted: details.duration_formatted || prev.duration_formatted,
          resolution: details.resolution || prev.resolution
        }));
      }
    }).catch(err => {
      console.log("Session details fetch fallback:", err);
    });

    setMessages([
      {
        id: 'welcome-job',
        role: 'assistant',
        content: `**Loaded uploaded video:** \`${jobSession.filename}\`.\n\nReady for multimodal analysis with **${selectedModel}** via NVIDIA NIM. Ask me any question about the concepts, formulas, code, or scenes in this video!`
      }
    ]);
  };

  const handleSendMessage = async (textToSend, modelOverride = null) => {
    const query = (textToSend || inputMessage).trim();
    if (!query || isAsking || !session) return;

    if (!serverHasKey && !apiKey.trim()) {
      setIsKeyModalOpen(true);
      return;
    }

    const modelToUse = modelOverride || selectedModel;
    const userMsgId = Date.now().toString();
    const newHistory = [...messages, { id: userMsgId, role: 'user', content: query }];
    setMessages(newHistory);
    setInputMessage('');
    setIsAsking(true);

    try {
      const formattedHistory = newHistory
        .filter(m => m.id !== 'welcome' && m.id !== 'welcome-job' && !m.isError && m.id !== userMsgId)
        .map(m => ({ role: m.role, content: m.content }));

      const res = await askVideoQA({
        sessionId: session.session_id,
        message: query,
        history: formattedHistory,
        apiKey: apiKey.trim() || null,
        model: modelToUse
      });

      setMessages(prev => [
        ...prev,
        {
          id: (Date.now() + 1).toString(),
          role: 'assistant',
          content: res.response,
          model: res.model
        }
      ]);
    } catch (err) {
      const errMsg = err.response?.data?.detail || err.message || "Failed to get a response from NVIDIA API.";
      const isTimeoutOrLoad = errMsg.toLowerCase().includes("took too long") ||
        errMsg.toLowerCase().includes("high load") ||
        errMsg.toLowerCase().includes("timed out") ||
        errMsg.toLowerCase().includes("timeout") ||
        errMsg.toLowerCase().includes("504") ||
        errMsg.toLowerCase().includes("503");
      const canRetryWith11B = (modelToUse.includes('120b') || modelToUse.includes('90b')) && isTimeoutOrLoad;

      setMessages(prev => [
        ...prev,
        {
          id: (Date.now() + 1).toString(),
          role: 'assistant',
          content: `⚠️ **NVIDIA API Error:** ${errMsg}\n\nPlease verify that your NVIDIA API key is valid at [build.nvidia.com](https://build.nvidia.com).`,
          isError: true,
          canRetryWith11B,
          retryQuery: query
        }
      ]);
      if (err.response?.status === 401 || errMsg.includes('API Key')) {
        setIsKeyModalOpen(true);
      }
    } finally {
      setIsAsking(false);
    }
  };

  const handleSaveKey = async (e) => {
    e.preventDefault();
    const cleanKey = keyInput.trim();
    if (!cleanKey) return;

    setKeySaveStatus({ loading: true, message: '', error: false });
    try {
      await saveQANvidiaKey(cleanKey);
      localStorage.setItem('nvidia_api_key', cleanKey);
      setApiKey(cleanKey);
      setServerHasKey(true);
      setMaskedServerKey(cleanKey.slice(0, 7) + '...' + cleanKey.slice(-4));
      setKeySaveStatus({ loading: false, message: 'Key saved successfully and activated!', error: false });
      setTimeout(() => {
        setIsKeyModalOpen(false);
        setKeySaveStatus({ loading: false, message: '', error: false });
        setKeyInput('');
      }, 1200);
    } catch (err) {
      setKeySaveStatus({
        loading: false,
        message: err.response?.data?.detail || 'Failed to save key.',
        error: true
      });
    }
  };

  const seekToTimestamp = (seconds) => {
    if (videoRef.current) {
      videoRef.current.currentTime = seconds;
      videoRef.current.play().catch(() => { });
    }
  };

  const copyToClipboard = (text, id) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  return (
    <div className="w-full max-w-6xl mx-auto py-4 px-2 sm:px-4">
      {/* Top Banner & Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-8">
        <div>
          <div className="flex items-center gap-2 mb-2">
            <span className="px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 flex items-center gap-1.5 shadow-[0_0_15px_rgba(16,185,129,0.2)]">
              <Cpu className="w-3.5 h-3.5" />
              NVIDIA NIM API
            </span>
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-zinc-800 text-zinc-300 border border-white/5">
              Multimodal Vision LLM
            </span>
          </div>
          <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight bg-gradient-to-r from-emerald-400 via-teal-300 to-indigo-400 bg-clip-text text-transparent">
            Video Intelligence Studio
          </h1>
        </div>

        {/* Model Selector & Key Config */}
        <div className="flex flex-wrap items-center gap-3">
          {/* Model dropdown */}
          <div className="relative">
            <select
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              className="bg-zinc-900 border border-white/10 hover:border-emerald-500/40 text-xs sm:text-sm text-zinc-200 py-2.5 px-3.5 pr-8 rounded-xl appearance-none focus:outline-none focus:ring-1 focus:ring-emerald-500/50 cursor-pointer transition-all shadow-inner"
            >
              {NVIDIA_MODELS.map((m) => (
                <option key={m.id} value={m.id} className="bg-zinc-950 text-zinc-200">
                  {m.name} ({m.badge})
                </option>
              ))}
            </select>
            <div className="pointer-events-none absolute inset-y-0 right-0 flex items-center px-2.5 text-zinc-400">
              <ChevronRight className="w-4 h-4 rotate-90" />
            </div>
          </div>

          {/* API Key Status / Button */}
          <button
            onClick={() => setIsKeyModalOpen(true)}
            className={`px-3.5 py-2.5 rounded-xl text-xs sm:text-sm font-semibold flex items-center gap-2 transition-all border ${serverHasKey || apiKey
                ? 'bg-zinc-900 border-emerald-500/30 text-emerald-300 hover:border-emerald-400/60 shadow-[0_0_12px_rgba(16,185,129,0.1)]'
                : 'bg-amber-950/40 border-amber-500/40 text-amber-300 hover:border-amber-400 animate-pulse'
              }`}
          >
            <Key className="w-4 h-4" />
            <span>{serverHasKey || apiKey ? 'NVIDIA Key Configured' : 'Configure NVIDIA Key'}</span>
            <div className={`w-2 h-2 rounded-full ${serverHasKey || apiKey ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]' : 'bg-amber-400'}`} />
          </button>
        </div>
      </div>

      {/* Active Uploaded Video Switcher Bar */}
      {session && (
        <div className="bg-zinc-950/80 border border-white/10 rounded-2xl p-4 shadow-xl backdrop-blur-xl flex flex-col sm:flex-row items-center justify-between gap-4 mb-6">
          <div className="flex items-center gap-3">
            <div className="bg-emerald-500/10 p-2.5 rounded-xl border border-emerald-500/20 text-emerald-400">
              <VideoIcon className="w-5 h-5" />
            </div>
            <div>
              <span className="text-[10px] font-bold uppercase text-zinc-400 tracking-wider block">
                Active Uploaded Video for Q&A
              </span>
              <span className="text-sm font-semibold text-white">
                {session?.filename || 'Uploaded Video'}
              </span>
            </div>
          </div>

          {libraryJobs.length > 1 && (
            <div className="flex items-center gap-2">
              <span className="text-xs text-zinc-400 font-medium">Switch Video:</span>
              <select
                value={session?.session_id || ''}
                onChange={(e) => {
                  const match = libraryJobs.find(j => j.job_id === e.target.value);
                  if (match) handleSelectJob(match);
                }}
                className="bg-zinc-900 border border-white/15 text-zinc-200 text-xs rounded-xl px-3 py-2 cursor-pointer focus:outline-none focus:border-emerald-500 font-medium"
              >
                {libraryJobs.map(j => (
                  <option key={j.job_id} value={j.job_id}>
                    {j.metadata?.filename || `Video #${j.job_id.substring(0, 8)}`}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      )}

      {/* Main Workspace Layout */}
      {!session ? (
        /* Only shown if no uploaded video is selected or available */
        <motion.div
          initial={{ opacity: 0, y: 15 }}
          animate={{ opacity: 1, y: 0 }}
          className="space-y-8"
        >
          {libraryJobs.length > 0 ? (
            <div className="bg-zinc-950/80 border border-white/10 rounded-3xl p-8 backdrop-blur-2xl shadow-xl space-y-6">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-2xl font-bold text-white">Select an Uploaded Video for Q&A</h2>
                  <p className="text-sm text-zinc-400 mt-1">Choose which of your uploaded videos you'd like to analyze:</p>
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
                {libraryJobs.map((job) => (
                  <div
                    key={job.job_id}
                    onClick={() => handleSelectJob(job)}
                    className="p-5 rounded-2xl bg-zinc-900/60 hover:bg-zinc-900 border border-white/5 hover:border-emerald-500/40 cursor-pointer transition-all hover:scale-[1.02] group"
                  >
                    <div className="flex items-center gap-3 mb-2">
                      <div className="w-10 h-10 rounded-xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center shrink-0 group-hover:bg-emerald-500/20">
                        <VideoIcon className="w-5 h-5 text-emerald-400" />
                      </div>
                      <div className="overflow-hidden">
                        <p className="font-semibold text-sm text-zinc-200 truncate group-hover:text-emerald-300">
                          {job.metadata?.filename || `Job ${job.job_id.slice(0, 8)}`}
                        </p>
                        <p className="text-xs text-zinc-500">
                          {job.metadata?.resolution || '1080p'} • {job.metadata?.duration ? `${Math.round(job.metadata.duration)}s` : 'Video'}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center justify-between text-[11px] text-zinc-400 pt-3 border-t border-white/5">
                      <span>Status: {job.status}</span>
                      <span className="text-emerald-400 font-semibold flex items-center gap-1">
                        Start Q&A <ChevronRight className="w-3.5 h-3.5" />
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="text-center py-16 px-6 glass-panel max-w-xl mx-auto rounded-3xl border border-white/10 space-y-4">
              <div className="w-16 h-16 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center mx-auto text-emerald-400">
                <VideoIcon className="w-8 h-8" />
              </div>
              <h3 className="text-2xl font-bold text-white">No Video Uploaded Yet</h3>
              <p className="text-sm text-zinc-400 max-w-md mx-auto">
                The Question & Answer session analyzes the video you upload. Please upload a video first to begin.
              </p>
              <Link
                to="/upload"
                className="inline-flex items-center gap-2 px-6 py-3 bg-emerald-600 hover:bg-emerald-500 text-white rounded-xl text-sm font-bold shadow-lg hover:shadow-emerald-500/25 transition-all hover:scale-105"
              >
                <Upload className="w-4 h-4" />
                <span>Go to Upload Video</span>
              </Link>
            </div>
          )}
        </motion.div>
      ) : (
        /* Active Video & Chat Workspace */
        <motion.div
          initial={{ opacity: 0, y: 15 }}
          animate={{ opacity: 1, y: 0 }}
          className="grid grid-cols-1 lg:grid-cols-12 gap-6"
        >
          {/* Left Column: Video Player, Metadata, Frame Strip */}
          <div className="lg:col-span-5 space-y-5">
            {/* Video Player Card */}
            <div className="bg-zinc-950/80 border border-white/10 rounded-3xl p-5 backdrop-blur-2xl shadow-xl">
              <div className="flex items-center justify-between mb-3">
                <button
                  onClick={() => setSession(null)}
                  className="flex items-center gap-1.5 text-xs text-zinc-400 hover:text-white transition-colors"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  Switch Video
                </button>
                <span className="text-xs text-emerald-400 font-semibold font-mono">
                  {session.duration_formatted}
                </span>
              </div>

              <div className="rounded-2xl overflow-hidden bg-black aspect-video border border-white/10 relative shadow-inner">
                {videoUrl && (
                  <video
                    ref={videoRef}
                    src={videoUrl}
                    controls
                    className="w-full h-full object-contain"
                  />
                )}
              </div>

              {/* Video stats pills */}
              <div className="grid grid-cols-3 gap-2 mt-4 text-center">
                <div className="p-2.5 bg-zinc-900/60 rounded-xl border border-white/5">
                  <p className="text-[10px] uppercase tracking-wider text-zinc-500 font-bold">Resolution</p>
                  <p className="text-xs sm:text-sm font-bold text-zinc-200 mt-0.5">{session.resolution}</p>
                </div>
                <div className="p-2.5 bg-zinc-900/60 rounded-xl border border-white/5">
                  <p className="text-[10px] uppercase tracking-wider text-zinc-500 font-bold">Duration</p>
                  <p className="text-xs sm:text-sm font-bold text-zinc-200 mt-0.5">{session.duration_formatted}</p>
                </div>
                <div className="p-2.5 bg-zinc-900/60 rounded-xl border border-white/5">
                  <p className="text-[10px] uppercase tracking-wider text-zinc-500 font-bold">Keyframes</p>
                  <p className="text-xs sm:text-sm font-bold text-emerald-400 mt-0.5">{session.frames?.length || 0} Frames</p>
                </div>
              </div>
            </div>

            {/* Frame Timeline Strip */}
            <div className="bg-zinc-950/80 border border-white/10 rounded-3xl p-5 backdrop-blur-2xl shadow-xl">
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2">
                  <Clock className="w-4 h-4 text-emerald-400" />
                  <h4 className="font-bold text-sm text-zinc-200">Vision Frame Samples</h4>
                </div>
                <span className="text-[11px] text-zinc-500">Click to seek video</span>
              </div>

              <div className="grid grid-cols-4 gap-2.5 overflow-y-auto max-h-56 p-1">
                {session.frames?.map((frame, idx) => (
                  <div
                    key={frame.filename || idx}
                    onClick={() => seekToTimestamp(frame.timestamp)}
                    className="group relative rounded-xl overflow-hidden bg-zinc-900 border border-white/10 hover:border-emerald-400/80 cursor-pointer transition-all aspect-video"
                  >
                    <img
                      src={`http://localhost:8000${frame.url}`}
                      alt={`Frame ${idx + 1}`}
                      className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                    />
                    <div className="absolute inset-0 bg-black/30 group-hover:bg-transparent transition-colors flex items-center justify-center opacity-0 group-hover:opacity-100">
                      <Play className="w-4 h-4 text-white fill-white drop-shadow" />
                    </div>
                    <div className="absolute bottom-1 right-1 bg-black/80 px-1.5 py-0.5 rounded text-[10px] font-mono text-zinc-300 border border-white/10">
                      {frame.timestamp_formatted}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Right Column: AI Chat Console */}
          <div className="lg:col-span-7 flex flex-col h-[700px] bg-zinc-950/80 border border-white/10 rounded-3xl backdrop-blur-2xl shadow-2xl overflow-hidden">
            {/* Chat Header */}
            <div className="p-4 border-b border-white/5 bg-zinc-900/60 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-3">
                <div className="relative">
                  <div className="absolute inset-0 bg-emerald-500 rounded-full blur-md opacity-40" />
                  <div className="w-9 h-9 rounded-full bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center relative z-10">
                    <Sparkles className="w-4 h-4 text-emerald-400" />
                  </div>
                </div>
                <div>
                  <h3 className="font-bold text-sm text-zinc-100 flex items-center gap-2">
                    NVIDIA Video Analyst
                    <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-400 border border-emerald-500/30">
                      {selectedModel.includes('120b') ? '120B Super VL' : selectedModel.includes('omni') ? '30B Omni' : 'Bolt Fast VL'}
                    </span>
                  </h3>
                  <p className="text-xs text-zinc-500 truncate max-w-xs">{session.filename}</p>
                </div>
              </div>

              <button
                onClick={() => setMessages([{ id: 'reset', role: 'assistant', content: 'Conversation cleared. What would you like to ask about this video?' }])}
                className="text-xs text-zinc-500 hover:text-zinc-300 transition-colors px-2.5 py-1 rounded-lg border border-white/5 hover:bg-zinc-800"
              >
                Clear
              </button>
            </div>

            {/* Chat Messages Feed */}
            <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4 bg-zinc-900/20 custom-scrollbar">
              <AnimatePresence initial={false}>
                {messages.map((msg) => (
                  <motion.div
                    key={msg.id}
                    initial={{ opacity: 0, y: 8, scale: 0.98 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    className={`flex gap-3 ${msg.role === 'user' ? 'flex-row-reverse' : 'flex-row'}`}
                  >
                    <div className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 ${msg.role === 'user'
                        ? 'bg-indigo-500/20 text-indigo-400 border border-indigo-500/30'
                        : 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                      }`}>
                      {msg.role === 'user' ? <User className="w-4 h-4" /> : <Bot className="w-4 h-4" />}
                    </div>

                    <div className={`max-w-[85%] rounded-2xl p-4 text-sm leading-relaxed relative group ${msg.role === 'user'
                        ? 'bg-indigo-600/20 text-indigo-100 rounded-tr-sm border border-indigo-500/30'
                        : msg.isError
                          ? 'bg-red-950/40 text-red-200 rounded-tl-sm border border-red-500/40'
                          : 'bg-zinc-900/90 text-zinc-200 rounded-tl-sm border border-white/10 shadow-lg'
                      }`}>
                      <div className="whitespace-pre-wrap">{msg.content}</div>

                      {msg.canRetryWith11B && (
                        <div className="mt-3 pt-3 border-t border-red-500/20 flex flex-wrap items-center gap-2">
                          <button
                            onClick={() => {
                              setSelectedModel('nvidia/nemotron-3.5-bolt-e4b');
                              handleSendMessage(msg.retryQuery, 'nvidia/nemotron-3.5-bolt-e4b');
                            }}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-zinc-950 text-xs font-bold transition-all shadow-md active:scale-95 cursor-pointer"
                          >
                            <Sparkles className="w-3.5 h-3.5" />
                            Retry with Fast Bolt Model
                          </button>
                          <span className="text-[11px] text-zinc-400">
                            (Bolt E4B has lower queue latency on NVIDIA NIM)
                          </span>
                        </div>
                      )}

                      {/* Copy message button */}
                      {msg.role === 'assistant' && !msg.isError && (
                        <button
                          onClick={() => copyToClipboard(msg.content, msg.id)}
                          className="absolute top-2 right-2 p-1.5 rounded-lg bg-zinc-800/80 text-zinc-400 hover:text-white opacity-0 group-hover:opacity-100 transition-opacity"
                          title="Copy response"
                        >
                          {copiedId === msg.id ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                        </button>
                      )}
                    </div>
                  </motion.div>
                ))}
              </AnimatePresence>

              {isAsking && (
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex gap-3">
                  <div className="w-8 h-8 rounded-full bg-emerald-500/20 text-emerald-400 flex items-center justify-center border border-emerald-500/30 shrink-0">
                    <Bot className="w-4 h-4" />
                  </div>
                  <div className="bg-zinc-900/90 rounded-2xl rounded-tl-sm p-4 border border-white/10 flex items-center gap-3">
                    <Loader2 className="w-4 h-4 animate-spin text-emerald-400" />
                    <span className="text-xs text-zinc-400 font-medium">
                      {selectedModel.includes('120b')
                        ? "Nemotron 3.5 Super VL 120B is reasoning over video frames..."
                        : selectedModel.includes('omni')
                          ? "Nemotron 3 Nano Omni 30B is analyzing video frames..."
                          : "Nemotron 3.5 Bolt E4B is analyzing video frames..."}
                    </span>
                  </div>
                </motion.div>
              )}

              <div ref={chatEndRef} />
            </div>

            {/* Suggested Prompts Pill Strip */}
            {messages.length <= 2 && (
              <div className="p-3 bg-zinc-950/60 border-t border-white/5 flex gap-2 overflow-x-auto custom-scrollbar shrink-0">
                {SUGGESTED_PROMPTS.map((prompt, i) => (
                  <button
                    key={i}
                    onClick={() => handleSendMessage(prompt)}
                    disabled={isAsking}
                    className="whitespace-nowrap px-3 py-1.5 rounded-full text-xs bg-zinc-900 hover:bg-zinc-800 border border-white/5 hover:border-emerald-500/40 text-zinc-300 transition-all flex items-center gap-1.5 shrink-0"
                  >
                    <Sparkles className="w-3 h-3 text-emerald-400" />
                    {prompt}
                  </button>
                ))}
              </div>
            )}

            {/* Input Bar */}
            <div className="p-4 bg-zinc-950/90 border-t border-white/10 backdrop-blur-xl shrink-0">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSendMessage();
                }}
                className="relative flex items-center"
              >
                <input
                  type="text"
                  value={inputMessage}
                  onChange={(e) => setInputMessage(e.target.value)}
                  placeholder="Ask a question about actions, objects, or scenes in this video..."
                  disabled={isAsking}
                  className="w-full bg-zinc-900/90 border border-white/10 rounded-2xl py-3.5 pl-4 pr-12 text-sm text-zinc-200 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500/50 focus:ring-1 focus:ring-emerald-500/40 transition-all"
                />
                <button
                  type="submit"
                  disabled={!inputMessage.trim() || isAsking}
                  className="absolute right-2.5 p-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold disabled:opacity-30 disabled:hover:bg-emerald-500 transition-all shadow-md shadow-emerald-500/20"
                >
                  <Send className="w-4 h-4" />
                </button>
              </form>
              <div className="flex items-center justify-between text-[11px] text-zinc-500 mt-2 px-1">
                <span>Model: <strong className="text-zinc-400">{selectedModel}</strong></span>
                <span>Powered by NVIDIA NIM API</span>
              </div>
            </div>
          </div>
        </motion.div>
      )}

      {/* NVIDIA API Key Configuration Modal */}
      <AnimatePresence>
        {isKeyModalOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-md">
            <motion.div
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              className="relative w-full max-w-lg bg-zinc-950 border border-emerald-500/30 rounded-3xl p-6 sm:p-8 shadow-[0_0_50px_rgba(16,185,129,0.15)] text-zinc-200"
            >
              <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-emerald-500/20 text-emerald-400 border border-emerald-500/30">
                    <Key className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-lg font-bold text-white">NVIDIA API Key Setup</h3>
                    <p className="text-xs text-zinc-400">Required for Llama 3.2 90B Multimodal Vision</p>
                  </div>
                </div>
                <button
                  onClick={() => setIsKeyModalOpen(false)}
                  className="text-zinc-500 hover:text-white p-1 rounded-lg"
                >
                  ✕
                </button>
              </div>

              {serverHasKey ? (
                <div className="p-3.5 mb-5 rounded-2xl bg-emerald-950/40 border border-emerald-500/30 flex items-center gap-3">
                  <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
                  <div className="text-xs">
                    <p className="font-semibold text-emerald-300">NVIDIA API Key Active</p>
                    <p className="text-zinc-400 font-mono mt-0.5">{maskedServerKey || 'Active in system'}</p>
                  </div>
                </div>
              ) : (
                <div className="p-3.5 mb-5 rounded-2xl bg-amber-950/40 border border-amber-500/30 flex items-start gap-3">
                  <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
                  <div className="text-xs">
                    <p className="font-semibold text-amber-300">No Key Configured Yet</p>
                    <p className="text-zinc-400 mt-0.5">
                      You can get a 100% free API key with 1,000 complimentary credits from NVIDIA.
                    </p>
                  </div>
                </div>
              )}

              {/* Step by step guide */}
              <div className="mb-6 p-4 rounded-2xl bg-zinc-900/60 border border-white/5 space-y-2 text-xs">
                <p className="font-bold text-zinc-200 uppercase tracking-wider text-[10px]">How to get your free key:</p>
                <ol className="list-decimal list-inside space-y-1 text-zinc-400 leading-relaxed">
                  <li>Visit <a href="https://build.nvidia.com" target="_blank" rel="noreferrer" className="text-emerald-400 underline inline-flex items-center gap-0.5">build.nvidia.com <ExternalLink className="w-3 h-3" /></a></li>
                  <li>Sign in or create a free account (1,000 free inference credits included).</li>
                  <li>Go to <strong>API Keys</strong> and generate a key (starts with <code className="text-emerald-300">nvapi-...</code>).</li>
                  <li>Paste the key below to activate instant Video Intelligence!</li>
                </ol>
              </div>

              <form onSubmit={handleSaveKey} className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-zinc-400 mb-2">
                    Enter NVIDIA API Key
                  </label>
                  <input
                    type="password"
                    placeholder="nvapi-xxxxxxxxxxxxxxxxxxxxxxxx"
                    value={keyInput}
                    onChange={(e) => setKeyInput(e.target.value)}
                    className="w-full bg-zinc-900 border border-white/10 rounded-xl px-4 py-3 text-sm text-zinc-200 placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500/50 font-mono"
                  />
                </div>

                {keySaveStatus.message && (
                  <p className={`text-xs ${keySaveStatus.error ? 'text-red-400' : 'text-emerald-400'}`}>
                    {keySaveStatus.message}
                  </p>
                )}

                <div className="flex justify-end gap-3 pt-2">
                  <button
                    type="button"
                    onClick={() => setIsKeyModalOpen(false)}
                    className="px-4 py-2 rounded-xl text-xs font-semibold text-zinc-400 hover:text-white"
                  >
                    Close
                  </button>
                  <button
                    type="submit"
                    disabled={!keyInput.trim() || keySaveStatus.loading}
                    className="px-6 py-2.5 rounded-xl text-xs font-bold bg-emerald-500 hover:bg-emerald-400 text-black shadow-lg shadow-emerald-500/20 transition-all disabled:opacity-50 flex items-center gap-2"
                  >
                    {keySaveStatus.loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <SaveIcon className="w-3.5 h-3.5" />}
                    Save & Activate
                  </button>
                </div>
              </form>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}

function SaveIcon(props) {
  return (
    <svg {...props} fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
    </svg>
  );
}
