import React, { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { getJobs, deleteJob, retryJob } from '../services/api';
import { RefreshCw, Trash2, Download, AlertCircle, PlayCircle, Loader2, Sparkles, ExternalLink } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import VideoScorecard from '../components/VideoScorecard';
import { formatMB } from '../utils/format';

export default function History() {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [expandedScorecardId, setExpandedScorecardId] = useState(null);
  const navigate = useNavigate();

  const fetchJobs = async () => {
    setLoading(true);
    try {
      const data = await getJobs();
      setJobs(data);
    } catch (error) {
      console.error("Failed to fetch jobs:", error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchJobs();
    const interval = setInterval(fetchJobs, 5000); // refresh every 5s
    return () => clearInterval(interval);
  }, []);

  const handleDelete = async (jobId) => {
    if (!window.confirm("Are you sure you want to delete this job and its files?")) return;
    try {
      await deleteJob(jobId);
      setJobs(jobs.filter(j => j.job_id !== jobId));
    } catch (error) {
      console.error("Failed to delete job:", error);
    }
  };

  const handleRetry = async (jobId) => {
    try {
      await retryJob(jobId);
      navigate(`/processing/${jobId}`);
    } catch (error) {
      alert("Failed to retry job. " + (error.response?.data?.detail || error.message));
    }
  };

  const getStatusColor = (status) => {
    switch (status) {
      case 'completed': return 'text-emerald-400 bg-emerald-400/10 border-emerald-500/20';
      case 'failed':
      case 'interrupted': return 'text-red-400 bg-red-400/10 border-red-500/20';
      case 'processing': return 'text-indigo-400 bg-indigo-400/10 border-indigo-500/20';
      default: return 'text-zinc-400 bg-zinc-800 border-zinc-700';
    }
  };

  const formatSize = (bytes) => {
    if (bytes == null) return 'Missing: size_bytes';
    return formatMB(bytes);
  };

  return (
    <motion.div 
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -20 }}
      transition={{ duration: 0.3 }}
      className="w-full"
    >
      <div className="flex justify-between items-center mb-8">
        <div>
          <h2 className="text-4xl font-bold bg-gradient-to-r from-white to-zinc-400 bg-clip-text text-transparent tracking-tight">
            Job History
          </h2>
          <p className="text-zinc-400 mt-2 text-lg">Manage your compressed videos</p>
        </div>
        <button 
          onClick={fetchJobs}
          className="p-3 bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 rounded-xl text-zinc-300 transition-all shadow-lg hover:shadow-indigo-500/10 flex items-center gap-2"
        >
          <RefreshCw className={`w-5 h-5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      <div className="space-y-4">
        <AnimatePresence>
          {jobs.length === 0 && !loading && (
            <motion.div 
              initial={{ opacity: 0 }} 
              animate={{ opacity: 1 }} 
              className="text-center p-12 glass-panel text-zinc-400 text-lg"
            >
              No jobs found. Go upload a video!
            </motion.div>
          )}

          {jobs.map((job, index) => (
            <motion.div
              key={job.job_id}
              initial={{ opacity: 0, x: -20 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, scale: 0.95 }}
              transition={{ delay: index * 0.05 }}
              className="glass-panel p-6 group relative overflow-hidden"
            >
              <div className="absolute inset-0 bg-gradient-to-r from-indigo-500/5 to-purple-500/5 opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none"></div>
              <div className="flex flex-col md:flex-row gap-4 items-start md:items-center justify-between relative z-10">
                
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-3 mb-3">
                    <span className="font-mono text-sm text-zinc-400 bg-zinc-950/50 px-2 py-1 rounded">#{job.job_id.substring(0,8)}</span>
                    <span className={`px-3 py-1 rounded-full text-xs font-bold border ${getStatusColor(job.status)} uppercase tracking-wider`}>
                      {job.status}
                    </span>
                    <span className="text-xs text-zinc-500 font-medium">
                      {new Date(job.created_at).toLocaleString('en-US')}
                    </span>
                  </div>
                  
                  <p className="text-white text-lg font-medium truncate mb-2">
                    {job.message || 'Processing...'}
                  </p>
                  
                  {job.status === 'completed' && job.metadata?.compression_results && (
                    <div className="text-sm text-zinc-400 flex gap-4 mt-2 bg-zinc-950/50 inline-flex p-2 rounded-lg border border-white/5">
                      <span>Original: <strong className="text-zinc-200">{formatSize(job.metadata.compression_results.original_size_bytes)}</strong></span>
                      <span className="text-emerald-400">
                        New: <strong>{formatSize(job.metadata.compression_results.compressed_size_bytes)}</strong>
                      </span>
                    </div>
                  )}

                  {job.error && (
                    <div className="text-sm text-red-400 bg-red-400/10 p-3 rounded-xl mt-2 flex items-start gap-2 border border-red-500/20">
                      <AlertCircle className="w-5 h-5 mt-0.5 flex-shrink-0" />
                      <span>{job.error}</span>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap gap-2.5 w-full md:w-auto items-center">
                  {job.status === 'completed' && (
                    <button
                      onClick={() => setExpandedScorecardId(expandedScorecardId === job.job_id ? null : job.job_id)}
                      className={`flex-1 md:flex-none flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border ${
                        expandedScorecardId === job.job_id
                          ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30 shadow-md shadow-emerald-500/10'
                          : 'bg-zinc-800 hover:bg-zinc-700 text-zinc-200 border-white/10 hover:border-emerald-500/30'
                      }`}
                    >
                      <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
                      <span>{expandedScorecardId === job.job_id ? 'Hide Scorecard' : 'Scorecard'}</span>
                    </button>
                  )}

                  {job.status === 'completed' && (
                    <Link
                      to={`/video-qa?jobId=${job.job_id}`}
                      className="flex-1 md:flex-none flex items-center justify-center gap-1.5 px-3.5 py-2.5 bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 hover:border-emerald-500/50 rounded-xl text-xs font-bold transition-all"
                    >
                      <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
                      <span>Video QA</span>
                    </Link>
                  )}

                  {job.status === 'completed' && (
                    <a
                      href={`http://localhost:8000/api/videos/download/${job.job_id}`}
                      className="flex-1 md:flex-none flex items-center justify-center gap-1.5 px-4 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-xl text-xs font-bold transition-colors shadow-lg hover:shadow-indigo-500/25"
                      download
                    >
                      <Download className="w-4 h-4" />
                      Download
                    </a>
                  )}

                  {job.status === 'processing' && (
                    <button
                      onClick={() => navigate(`/processing/${job.job_id}`)}
                      className="flex-1 md:flex-none flex items-center justify-center gap-2 px-5 py-2.5 bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-300 rounded-xl font-medium transition-colors border border-indigo-500/30"
                    >
                      <Loader2 className="w-5 h-5 animate-spin" />
                      View
                    </button>
                  )}

                  {(job.status === 'failed' || job.status === 'interrupted') && (
                    <button
                      onClick={() => handleRetry(job.job_id)}
                      className="flex-1 md:flex-none flex items-center justify-center gap-2 px-5 py-2.5 bg-amber-500/20 hover:bg-amber-500/30 text-amber-400 rounded-xl font-medium transition-colors border border-amber-500/30"
                    >
                      <RefreshCw className="w-5 h-5" />
                      Retry
                    </button>
                  )}

                  <button
                    onClick={() => handleDelete(job.job_id)}
                    className="flex items-center justify-center p-2.5 bg-red-500/10 hover:bg-red-500/20 text-red-400 rounded-xl transition-colors border border-red-500/20 hover:border-red-500/40"
                    title="Delete Job"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>

              {/* Individual Video Scorecard Expansion */}
              <AnimatePresence>
                {expandedScorecardId === job.job_id && (
                  <motion.div
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: 'auto' }}
                    exit={{ opacity: 0, height: 0 }}
                    className="mt-6 pt-6 border-t border-white/10 space-y-4"
                  >
                    <div className="flex items-center justify-between pb-1 flex-wrap gap-2">
                      <span className="text-xs text-zinc-400 font-medium">
                        Individual Video Scorecard for #{job.job_id.substring(0, 8)}
                      </span>
                      <button
                        onClick={() => navigate(`/evaluation?jobId=${job.job_id}`)}
                        className="text-xs font-semibold text-indigo-400 hover:text-indigo-300 flex items-center gap-1 transition-colors"
                      >
                        <span>Open in Dedicated Performance Page</span>
                        <ExternalLink className="w-3 h-3" />
                      </button>
                    </div>
                    <VideoScorecard jobId={job.job_id} jobData={job} compact={false} />
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </motion.div>
  );
}
