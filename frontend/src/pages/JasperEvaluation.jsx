import React, { useState, useEffect } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  Sparkles, Film, ChevronDown, Check, ArrowLeft, RefreshCw, Layers
} from 'lucide-react';
import { getJobs } from '../services/api';
import VideoScorecard from '../components/VideoScorecard';

export default function JasperEvaluation() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  const [jobs, setJobs] = useState([]);
  const [selectedJobId, setSelectedJobId] = useState(searchParams.get('jobId') || null);
  const [loadingJobs, setLoadingJobs] = useState(true);

  // Fetch all completed jobs to populate the individual video selector
  const fetchJobs = async () => {
    setLoadingJobs(true);
    try {
      const data = await getJobs();
      // Filter completed jobs first, then others
      const completed = (data || []).filter(j => j.status === 'completed');
      setJobs(completed.length > 0 ? completed : (data || []));

      // If no jobId specified in URL query, default to the latest completed video
      const urlJobId = searchParams.get('jobId');
      if (urlJobId) {
        setSelectedJobId(urlJobId);
      } else if (completed.length > 0 && !selectedJobId) {
        setSelectedJobId(completed[0].job_id);
      }
    } catch (err) {
      console.error('Failed to fetch jobs for scorecard:', err);
    } finally {
      setLoadingJobs(false);
    }
  };

  useEffect(() => {
    fetchJobs();
  }, []);

  // Sync selectedJobId with URL params
  const handleSelectJob = (id) => {
    setSelectedJobId(id);
    if (id) {
      setSearchParams({ jobId: id });
    } else {
      setSearchParams({});
    }
  };

  // Find currently selected job object
  const currentJob = jobs.find(j => j.job_id === selectedJobId);
  const currentFilename = currentJob?.metadata?.filename || (selectedJobId ? `Video #${selectedJobId.substring(0, 8)}` : null);

  return (
    <div className="w-full max-w-4xl mx-auto space-y-6 pb-16">
      
      {/* Video Selector Bar */}
      <div className="bg-zinc-950/80 border border-white/10 rounded-2xl p-4 shadow-xl backdrop-blur-xl flex flex-col sm:flex-row items-center justify-between gap-4">
        <div className="flex items-center gap-3 w-full sm:w-auto">
          <div className="bg-emerald-500/10 p-2.5 rounded-xl border border-emerald-500/20 text-emerald-400">
            <Film className="w-5 h-5" />
          </div>
          <div>
            <span className="text-[11px] font-bold uppercase text-zinc-400 tracking-wider block">
              Review Processed Video
            </span>
            <span className="text-sm font-semibold text-white">
              {currentFilename ? currentFilename : 'Select a Video to Review'}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-3 w-full sm:w-auto justify-end">
          <div className="relative w-full sm:w-auto min-w-[280px]">
            <select
              value={selectedJobId || ''}
              onChange={(e) => handleSelectJob(e.target.value || null)}
              className="w-full bg-zinc-900 border border-white/15 text-zinc-200 text-xs rounded-xl px-3.5 py-2.5 appearance-none focus:outline-none focus:border-indigo-500 transition-colors pr-8 font-medium cursor-pointer"
            >
              {jobs.length > 0 ? (
                <>
                  <optgroup label="Your Processed Videos">
                    {jobs.map((j, idx) => {
                      const name = j.metadata?.filename || `Video #${j.job_id.substring(0, 8)}`;
                      const saved = j.metadata?.compression_results
                        ? `${Math.round(((j.metadata.compression_results.original_size_bytes - j.metadata.compression_results.compressed_size_bytes) / j.metadata.compression_results.original_size_bytes) * 100)}% Saved`
                        : `${j.status}`;
                      const label = idx === 0 
                        ? `${name} (Latest • ${saved})`
                        : `${name} (Run #${jobs.length - idx} • ${saved})`;
                      return (
                        <option key={j.job_id} value={j.job_id}>
                          {label}
                        </option>
                      );
                    })}
                  </optgroup>
                  <option value="">Standard Baseline Benchmark (Demo)</option>
                </>
              ) : (
                <option value="">Standard Baseline Benchmark (Demo)</option>
              )}
            </select>
            <ChevronDown className="w-4 h-4 text-zinc-400 absolute right-2.5 top-3 pointer-events-none" />
          </div>

          <button
            onClick={fetchJobs}
            title="Refresh videos list"
            className="p-2.5 bg-zinc-900 hover:bg-zinc-800 border border-white/10 rounded-xl text-zinc-400 hover:text-white transition-colors"
          >
            <RefreshCw className={`w-4 h-4 ${loadingJobs ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Render the Scorecard for the currently selected individual video */}
      <VideoScorecard 
        key={selectedJobId || 'default'}
        jobId={selectedJobId}
        jobData={currentJob}
        title={currentFilename ? `Quality & Compression: ${currentFilename}` : 'Video Quality & Compression Benchmark'}
        subtitle="Compare file size reduction against visual quality to ensure lecture text and slides remain crystal clear."
      />

    </div>
  );
}
