import React, { useRef, useState, useEffect } from 'react';
import { motion } from 'framer-motion';
import { Maximize, Minimize, Play, Pause, Volume2, VolumeX } from 'lucide-react';

export default function BeforeAfterPlayer({ originalUrl, compressedUrl, compact = false }) {
  const [sliderPosition, setSliderPosition] = useState(50);
  const [isDragging, setIsDragging] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isMuted, setIsMuted] = useState(true); // Default to muted for autoplay compatibility
  
  const containerRef = useRef(null);
  const originalVideoRef = useRef(null);
  const compressedVideoRef = useRef(null);

  // Synchronize playback between the two videos
  useEffect(() => {
    const orig = originalVideoRef.current;
    const comp = compressedVideoRef.current;

    if (!orig || !comp) return;

    const handlePlay = () => { setIsPlaying(true); comp.play().catch(e => console.log(e)); };
    const handlePause = () => { setIsPlaying(false); comp.pause(); };
    
    // Force sync if they drift by more than 0.1s
    const handleTimeUpdate = () => {
      if (Math.abs(orig.currentTime - comp.currentTime) > 0.1) {
        comp.currentTime = orig.currentTime;
      }
    };

    const handleWaiting = () => comp.pause();
    const handlePlaying = () => { if (isPlaying) comp.play(); };

    orig.addEventListener('play', handlePlay);
    orig.addEventListener('pause', handlePause);
    orig.addEventListener('timeupdate', handleTimeUpdate);
    orig.addEventListener('waiting', handleWaiting);
    orig.addEventListener('playing', handlePlaying);

    return () => {
      orig.removeEventListener('play', handlePlay);
      orig.removeEventListener('pause', handlePause);
      orig.removeEventListener('timeupdate', handleTimeUpdate);
      orig.removeEventListener('waiting', handleWaiting);
      orig.removeEventListener('playing', handlePlaying);
    };
  }, [isPlaying]);

  const handleMove = (clientX) => {
    if (!containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    const x = Math.max(0, Math.min(clientX - rect.left, rect.width));
    const percent = (x / rect.width) * 100;
    setSliderPosition(percent);
  };

  const onMouseMove = (e) => {
    if (!isDragging) return;
    handleMove(e.clientX);
  };

  const onTouchMove = (e) => {
    if (!isDragging) return;
    handleMove(e.touches[0].clientX);
  };

  const togglePlay = () => {
    if (!originalVideoRef.current) return;
    if (isPlaying) {
      originalVideoRef.current.pause();
    } else {
      originalVideoRef.current.play();
    }
  };

  const toggleMute = () => {
    setIsMuted(!isMuted);
  };

  return (
    <div className={compact ? 'w-full' : 'w-full max-w-4xl mx-auto my-8'}>
      <div 
        ref={containerRef}
        className={`relative w-full rounded-2xl overflow-hidden bg-black shadow-[0_20px_50px_rgba(0,0,0,0.5)] border border-white/10 group select-none ${
          compact ? 'h-44' : 'aspect-video'
        }`}
        onMouseMove={onMouseMove}
        onTouchMove={onTouchMove}
        onMouseUp={() => setIsDragging(false)}
        onMouseLeave={() => setIsDragging(false)}
        onTouchEnd={() => setIsDragging(false)}
      >
        {/* Compressed Video (Background / Right Side) */}
        <video
          ref={compressedVideoRef}
          src={compressedUrl}
          className="absolute inset-0 w-full h-full object-cover pointer-events-none"
          muted={true} // Slave video is always muted
          loop
          playsInline
        />

        {/* Original Video (Foreground / Left Side with Clipping) */}
        <div 
          className="absolute inset-0 overflow-hidden"
          style={{ width: `${sliderPosition}%` }}
        >
          <video
            ref={originalVideoRef}
            src={originalUrl}
            className="absolute inset-0 w-full h-full object-cover pointer-events-none"
            style={{ width: '100vw', maxWidth: containerRef.current ? containerRef.current.clientWidth + 'px' : '100%' }}
            muted={isMuted}
            loop
            playsInline
          />
        </div>

        {/* Labels */}
        <div className="absolute top-4 left-4 bg-black/60 backdrop-blur-md text-white px-3 py-1.5 rounded-lg text-sm font-bold border border-white/10 shadow-lg pointer-events-none opacity-0 group-hover:opacity-100 transition-opacity">
          Original
        </div>
        <div className="absolute top-4 right-4 bg-emerald-500/80 backdrop-blur-md text-white px-3 py-1.5 rounded-lg text-sm font-bold shadow-lg pointer-events-none opacity-0 group-hover:opacity-100 transition-opacity">
          Compressed (AI)
        </div>

        {/* Slider Handle */}
        <div 
          className="absolute inset-y-0 w-1 bg-white cursor-ew-resize hover:w-1.5 transition-all shadow-[0_0_10px_rgba(0,0,0,0.5)] flex items-center justify-center"
          style={{ left: `calc(${sliderPosition}% - 2px)` }}
          onMouseDown={() => setIsDragging(true)}
          onTouchStart={() => setIsDragging(true)}
        >
          <div className="w-8 h-8 bg-white rounded-full shadow-[0_0_15px_rgba(0,0,0,0.3)] flex items-center justify-center text-zinc-900 absolute">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6"></polyline>
            </svg>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" className="rotate-180 absolute">
              <polyline points="15 18 9 12 15 6"></polyline>
            </svg>
          </div>
        </div>

        {/* Controls Overlay */}
        <div className="absolute bottom-0 inset-x-0 p-4 bg-gradient-to-t from-black/80 to-transparent opacity-0 group-hover:opacity-100 transition-opacity flex justify-between items-center">
          <button 
            onClick={togglePlay}
            className="w-10 h-10 flex items-center justify-center bg-white/20 hover:bg-white/30 backdrop-blur-md rounded-full text-white transition-colors"
          >
            {isPlaying ? <Pause className="w-5 h-5" /> : <Play className="w-5 h-5 ml-1" />}
          </button>
          
          <button 
            onClick={toggleMute}
            className="w-10 h-10 flex items-center justify-center bg-white/20 hover:bg-white/30 backdrop-blur-md rounded-full text-white transition-colors"
          >
            {isMuted ? <VolumeX className="w-5 h-5" /> : <Volume2 className="w-5 h-5" />}
          </button>
        </div>
      </div>
      
      <p className="text-center text-zinc-500 text-sm mt-3 flex items-center justify-center gap-2">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12h14"></path><path d="m12 5 7 7-7 7"></path></svg>
        Drag the slider to compare quality
      </p>
    </div>
  );
}
