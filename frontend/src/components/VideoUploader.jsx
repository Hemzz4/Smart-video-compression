import React, { useCallback, useState } from 'react';
import { UploadCloud, CheckCircle2 } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

export default function VideoUploader({ onUpload, disabled }) {
  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);

  const handleDrag = useCallback((e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === "dragenter" || e.type === "dragover") {
      setDragActive(true);
    } else if (e.type === "dragleave") {
      setDragActive(false);
    }
  }, []);

  const handleDrop = useCallback((e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      const file = e.dataTransfer.files[0];
      setSelectedFile(file);
    }
  }, []);

  const handleChange = (e) => {
    e.preventDefault();
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      setSelectedFile(file);
    }
  };

  const handleUpload = () => {
    if (selectedFile && !disabled) {
      onUpload(selectedFile);
    }
  };

  return (
    <div className="flex flex-col items-center justify-center w-full relative">
      <div className={`absolute -inset-1 rounded-2xl blur-md opacity-20 transition-all duration-500 pointer-events-none ${dragActive ? 'bg-indigo-500 opacity-60' : 'bg-transparent'}`}></div>
      
      <motion.label
        htmlFor="dropzone-file"
        animate={{
          scale: dragActive ? 1.02 : 1,
          borderColor: dragActive ? '#818cf8' : 'rgba(255,255,255,0.1)',
          backgroundColor: dragActive ? 'rgba(99, 102, 241, 0.1)' : 'rgba(24, 24, 27, 0.5)',
          boxShadow: dragActive ? '0 0 30px rgba(99, 102, 241, 0.2)' : 'none'
        }}
        transition={{ type: 'spring', stiffness: 300, damping: 20 }}
        className={`relative flex flex-col items-center justify-center w-full h-64 border-2 border-dashed rounded-xl cursor-pointer overflow-hidden group
          ${disabled ? 'opacity-50 cursor-not-allowed' : 'hover:bg-zinc-900 hover:border-indigo-500/50 hover:shadow-lg'} 
        `}
        onDragEnter={handleDrag}
        onDragLeave={handleDrag}
        onDragOver={handleDrag}
        onDrop={handleDrop}
      >
        <div className="flex flex-col items-center justify-center pt-5 pb-6 relative z-10">
          <motion.div 
            animate={{ 
              scale: dragActive ? 1.2 : 1,
              backgroundColor: dragActive ? 'rgba(99, 102, 241, 0.2)' : 'rgba(39, 39, 42, 0.5)',
            }}
            className="p-4 rounded-full mb-4 shadow-[0_0_20px_rgba(99,102,241,0.4)] group-hover:bg-indigo-500/10 group-hover:scale-110 transition-all duration-500"
          >
            <UploadCloud className={`w-8 h-8 transition-colors duration-300 ${dragActive ? 'text-indigo-400' : 'text-zinc-400 group-hover:text-indigo-400'}`} />
          </motion.div>
          <p className="mb-2 text-sm text-zinc-400 text-center">
            <span className="font-semibold text-zinc-200">Click to upload</span> or drag and drop
          </p>
          <p className="text-xs text-zinc-500">MP4, MKV, MOV, WEBM, AVI (Max 2GB)</p>

          <AnimatePresence>
            {selectedFile && (
              <motion.div 
                initial={{ opacity: 0, y: 10, scale: 0.9 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, scale: 0.9 }}
                className="mt-6 p-3 bg-indigo-950/80 border border-indigo-500/50 rounded-lg text-sm text-indigo-300 font-medium truncate max-w-[250px] shadow-[0_0_15px_rgba(99,102,241,0.2)] flex items-center gap-2 backdrop-blur-sm"
              >
                <CheckCircle2 className="w-4 h-4 text-emerald-400 flex-shrink-0" />
                <span className="truncate">{selectedFile.name}</span>
                <span className="opacity-60 text-xs ml-1 flex-shrink-0">({(selectedFile.size / (1024 * 1024)).toFixed(1)} MB)</span>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
        <input
          id="dropzone-file"
          type="file"
          className="hidden"
          accept="video/*"
          onChange={handleChange}
          disabled={disabled}
        />
      </motion.label>

      <motion.button
        whileHover={{ scale: disabled || !selectedFile ? 1 : 1.02 }}
        whileTap={{ scale: disabled || !selectedFile ? 1 : 0.98 }}
        onClick={handleUpload}
        disabled={!selectedFile || disabled}
        className="w-full mt-6 bg-indigo-600 hover:bg-indigo-500 disabled:bg-zinc-800 disabled:text-zinc-500 disabled:border-white/5 disabled:shadow-none border border-indigo-500 text-white py-3.5 rounded-xl font-bold transition-colors duration-300 shadow-[0_0_20px_rgba(99,102,241,0.2)]"
      >
        {disabled ? 'Uploading...' : 'Continue'}
      </motion.button>
    </div>
  );
}
