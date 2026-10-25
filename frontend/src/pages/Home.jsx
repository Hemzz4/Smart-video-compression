import React, { useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Video } from 'lucide-react';
import { motion, useMotionValue, useSpring, useTransform } from 'framer-motion';

export default function Home() {
  const navigate = useNavigate();
  const cardRef = useRef(null);
  
  // 3D Tilt Effect Setup
  const x = useMotionValue(0);
  const y = useMotionValue(0);

  const mouseXSpring = useSpring(x, { stiffness: 300, damping: 30 });
  const mouseYSpring = useSpring(y, { stiffness: 300, damping: 30 });

  const rotateX = useTransform(mouseYSpring, [-0.5, 0.5], ["17.5deg", "-17.5deg"]);
  const rotateY = useTransform(mouseXSpring, [-0.5, 0.5], ["-17.5deg", "17.5deg"]);

  const handleMouseMove = (e) => {
    if (!cardRef.current) return;
    
    const rect = cardRef.current.getBoundingClientRect();
    const width = rect.width;
    const height = rect.height;
    
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;
    
    const xPct = mouseX / width - 0.5;
    const yPct = mouseY / height - 0.5;
    
    x.set(xPct);
    y.set(yPct);
  };

  const handleMouseLeave = () => {
    x.set(0);
    y.set(0);
  };

  return (
    <div className="flex flex-col items-center justify-center min-h-[80vh] text-center relative overflow-hidden" style={{ perspective: '1000px' }}>
      {/* Background Ambient Glows */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-2xl h-[520px] bg-indigo-500/30 blur-[110px] rounded-full pointer-events-none mix-blend-screen opacity-75 animate-pulse"></div>
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-md h-[340px] bg-purple-500/30 blur-[90px] rounded-full pointer-events-none mix-blend-screen opacity-65"></div>
      <div className="absolute top-1/3 left-1/3 w-72 h-72 bg-cyan-500/20 blur-[80px] rounded-full pointer-events-none mix-blend-screen"></div>

      <motion.div
        ref={cardRef}
        onMouseMove={handleMouseMove}
        onMouseLeave={handleMouseLeave}
        style={{
          rotateX,
          rotateY,
          transformStyle: "preserve-3d",
        }}
        initial={{ opacity: 0, y: 30, scale: 0.95 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.8, type: "spring", bounce: 0.2 }}
        className="relative z-10 glass-panel p-12 md:p-16 max-w-4xl mx-auto border border-white/10 shadow-[0_20px_50px_rgb(0,0,0,0.3)] shadow-indigo-500/10 backdrop-blur-xl group"
      >
        <div className="absolute inset-0 bg-gradient-to-br from-indigo-500/5 to-purple-500/5 opacity-0 group-hover:opacity-100 transition-opacity duration-700 pointer-events-none rounded-2xl"></div>

        <motion.div 
          style={{ translateZ: "50px" }}
          initial={{ scale: 0 }}
          animate={{ scale: 1 }}
          transition={{ delay: 0.2, type: "spring", stiffness: 200, damping: 15 }}
          className="relative inline-flex mb-8"
        >
          <div className="absolute inset-0 bg-indigo-500/30 blur-xl rounded-full scale-150 animate-pulse"></div>
          <div className="bg-gradient-to-br from-indigo-500/20 to-purple-500/20 p-5 rounded-3xl border border-indigo-500/30 shadow-[0_0_30px_rgba(99,102,241,0.2)] relative z-10 backdrop-blur-sm">
            <Video className="w-16 h-16 text-indigo-400 drop-shadow-[0_0_15px_rgba(99,102,241,0.5)]" />
          </div>
        </motion.div>

        <motion.h1 
          style={{ translateZ: "70px" }}
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3 }}
          className="text-5xl md:text-7xl font-extrabold tracking-tighter mb-12 text-transparent bg-clip-text bg-gradient-to-br from-white via-indigo-100 to-zinc-500 pb-2 drop-shadow-xl"
        >
          Smart Video Compression
        </motion.h1>
        
        <motion.div
          style={{ translateZ: "60px" }}
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.5 }}
        >
          <button
            onClick={() => navigate('/upload')}
            className="group relative inline-flex items-center justify-center px-10 py-5 font-bold text-white transition-all duration-300 bg-indigo-600 rounded-2xl focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-indigo-600 hover:bg-indigo-500 shadow-[0_10px_30px_rgba(99,102,241,0.4)] hover:shadow-[0_20px_40px_rgba(99,102,241,0.6)] overflow-hidden"
          >
            <div className="absolute inset-0 w-full h-full bg-gradient-to-r from-transparent via-white/20 to-transparent -translate-x-[100%] group-hover:animate-[shimmer_1.5s_infinite]"></div>
            <span className="relative z-10 text-lg tracking-wide drop-shadow-md">Start Compressing</span>
            <ArrowRight className="relative z-10 w-6 h-6 ml-3 group-hover:translate-x-2 transition-transform duration-300 drop-shadow-[0_0_8px_rgba(255,255,255,0.5)]" />
          </button>
        </motion.div>
      </motion.div>
    </div>
  );
}
