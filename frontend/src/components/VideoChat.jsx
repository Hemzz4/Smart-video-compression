import React, { useState, useRef, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Send, Bot, User, Loader2, Sparkles, Cpu, BookOpen, Calculator, ListChecks } from 'lucide-react';
import { askVideoQuestion } from '../services/api';

function FormattedContent({ text }) {
  if (!text) return null;

  // Split into lines to format headings, bullet points, and code
  const lines = text.split('\n');

  return (
    <div className="space-y-2 text-sm leading-relaxed">
      {lines.map((line, idx) => {
        const trimmed = line.trim();

        // Empty line
        if (!trimmed) {
          return <div key={idx} className="h-1.5" />;
        }

        // Headings
        if (trimmed.startsWith('### ')) {
          return (
            <h4 key={idx} className="text-emerald-300 font-bold text-sm mt-3 mb-1">
              {renderInline(trimmed.slice(4))}
            </h4>
          );
        }
        if (trimmed.startsWith('## ')) {
          return (
            <h3 key={idx} className="text-emerald-400 font-extrabold text-base mt-3 mb-1">
              {renderInline(trimmed.slice(3))}
            </h3>
          );
        }
        if (trimmed.startsWith('# ')) {
          return (
            <h2 key={idx} className="text-indigo-300 font-extrabold text-lg mt-3 mb-1">
              {renderInline(trimmed.slice(2))}
            </h2>
          );
        }

        // Bullet points
        if (trimmed.startsWith('* ') || trimmed.startsWith('- ')) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-2">
              <span className="text-emerald-400 font-bold mt-0.5">•</span>
              <span className="flex-1">{renderInline(trimmed.slice(2))}</span>
            </div>
          );
        }

        // Numbered list
        const numMatch = trimmed.match(/^(\d+)\.\s+(.*)/);
        if (numMatch) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-2">
              <span className="text-indigo-400 font-bold">{numMatch[1]}.</span>
              <span className="flex-1">{renderInline(numMatch[2])}</span>
            </div>
          );
        }

        // Standard paragraph
        return <p key={idx}>{renderInline(trimmed)}</p>;
      })}
    </div>
  );
}

function renderInline(str) {
  // Simple parser for **bold** and `code`
  const parts = [];
  let remaining = str;
  let key = 0;

  while (remaining.length > 0) {
    // Check for bold **text**
    const boldMatch = remaining.match(/^(.*?)\*\*(.+?)\*\*(.*)$/);
    // Check for inline code `text`
    const codeMatch = remaining.match(/^(.*?)`(.+?)`(.*)$/);

    if (boldMatch && (!codeMatch || boldMatch[1].length <= codeMatch[1].length)) {
      if (boldMatch[1]) {
        parts.push(<span key={key++}>{boldMatch[1]}</span>);
      }
      parts.push(
        <strong key={key++} className="font-bold text-white">
          {boldMatch[2]}
        </strong>
      );
      remaining = boldMatch[3];
    } else if (codeMatch) {
      if (codeMatch[1]) {
        parts.push(<span key={key++}>{codeMatch[1]}</span>);
      }
      parts.push(
        <code key={key++} className="px-1.5 py-0.5 bg-zinc-950 text-emerald-300 rounded text-xs font-mono border border-emerald-500/20">
          {codeMatch[2]}
        </code>
      );
      remaining = codeMatch[3];
    } else {
      parts.push(<span key={key++}>{remaining}</span>);
      break;
    }
  }

  return parts;
}

export default function VideoChat({ jobId }) {
  const [messages, setMessages] = useState([
    { 
      id: '1', 
      role: 'assistant', 
      content: 'Hi! I am Compression GPT, your Video Intelligence & Conceptual Tutor. I analyze on-screen text, whiteboards, code, formulas, and presentations to explain the concepts, algorithms, and ideas taught in this video. Ask me anything!' 
    }
  ]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef(null);

  const CONCEPT_QUICK_ACTIONS = [
    {
      label: 'Explain Concepts',
      icon: BookOpen,
      prompt: 'Explain the core concepts, theories, and algorithms taught in this video in detail.'
    },
    {
      label: 'Break Down Formulas',
      icon: Calculator,
      prompt: 'Break down all equations, formulas, and text written on the whiteboard/screen and explain how they work.'
    },
    {
      label: 'Key Takeaways & Steps',
      icon: ListChecks,
      prompt: 'Summarize the key ideas, step-by-step principles, and practical applications covered in this video.'
    }
  ];

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const sendQuestion = async (userMessage) => {
    if (!userMessage.trim() || isLoading) return;

    setMessages(prev => [...prev, { id: Date.now().toString(), role: 'user', content: userMessage }]);
    setIsLoading(true);

    const localKey = localStorage.getItem('nvidia_api_key') || null;

    try {
      const response = await askVideoQuestion(jobId, userMessage, localKey);
      setMessages(prev => [...prev, { 
        id: (Date.now() + 1).toString(), 
        role: 'assistant', 
        content: response.response 
      }]);
    } catch (error) {
      const detail = error.response?.data?.detail || error.message || 'Unknown error';
      const needsKeyHint = error.response?.status === 401 || /api key|unauthorized/i.test(detail);
      setMessages(prev => [...prev, { 
        id: (Date.now() + 1).toString(), 
        role: 'assistant', 
        content: needsKeyHint
          ? `${detail}. Please ensure your NVIDIA API key is configured.`
          : `Error querying AI model: ${detail}`
      }]);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!input.trim() || isLoading) return;
    const userMessage = input.trim();
    setInput('');
    await sendQuestion(userMessage);
  };

  const handleQuickAction = (promptText) => {
    if (isLoading) return;
    setInput('');
    sendQuestion(promptText);
  };

  return (
    <div className="flex flex-col h-[560px] w-full max-w-3xl mx-auto glass-panel overflow-hidden border border-emerald-500/20 rounded-3xl shadow-2xl mt-12 mb-8 relative">
      {/* Header */}
      <div className="bg-zinc-950/80 p-4 border-b border-white/5 flex items-center justify-between relative z-10 backdrop-blur-xl">
        <div className="flex items-center gap-3">
          <div className="relative">
            <div className="absolute inset-0 bg-emerald-500 rounded-full blur-md opacity-50"></div>
            <div className="w-8 h-8 rounded-full bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center relative z-10">
              <Cpu className="w-4 h-4 text-emerald-400" />
            </div>
          </div>
          <div>
            <h3 className="font-bold text-zinc-100 flex items-center gap-2">
              Compression GPT
              <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-300 border border-emerald-500/20 font-medium">
                Concept Tutor
              </span>
            </h3>
            <p className="text-xs text-indigo-400/80">Powered by NVIDIA Vision LLM • Reads Whiteboards & Concepts</p>
          </div>
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4 bg-zinc-900/30">
        <AnimatePresence initial={false}>
          {messages.map((msg) => (
            <motion.div
              key={msg.id}
              initial={{ opacity: 0, y: 10, scale: 0.95 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              className={`flex gap-3 ${msg.role === 'user' ? 'flex-row-reverse' : 'flex-row'}`}
            >
              <div className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 ${
                msg.role === 'user' ? 'bg-indigo-500/20 text-indigo-400 border border-indigo-500/30' : 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
              }`}>
                {msg.role === 'user' ? <User className="w-4 h-4" /> : <Bot className="w-4 h-4" />}
              </div>
              <div className={`max-w-[85%] rounded-2xl p-4 text-sm leading-relaxed ${
                msg.role === 'user' 
                  ? 'bg-indigo-500/20 text-indigo-100 rounded-tr-sm border border-indigo-500/30' 
                  : 'bg-zinc-800/80 text-zinc-200 rounded-tl-sm border border-white/5 shadow-inner'
              }`}>
                <FormattedContent text={msg.content} />
              </div>
            </motion.div>
          ))}
        </AnimatePresence>
        
        {isLoading && (
          <motion.div 
            initial={{ opacity: 0 }} 
            animate={{ opacity: 1 }} 
            className="flex gap-3"
          >
            <div className="w-8 h-8 rounded-full bg-emerald-500/20 text-emerald-400 flex items-center justify-center border border-emerald-500/30">
              <Bot className="w-4 h-4" />
            </div>
            <div className="bg-zinc-800/80 rounded-2xl rounded-tl-sm p-4 border border-white/5 flex items-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin text-emerald-400" />
              <span className="text-xs text-zinc-400">NVIDIA Vision is analyzing visual concepts & board notes...</span>
            </div>
          </motion.div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Concept Quick Actions */}
      <div className="px-4 py-2 bg-zinc-950/90 border-t border-white/5 flex flex-wrap gap-2 items-center">
        <span className="text-[11px] text-zinc-500 flex items-center gap-1">
          <Sparkles className="w-3 h-3 text-emerald-400" /> Concept Prompts:
        </span>
        {CONCEPT_QUICK_ACTIONS.map((action, i) => {
          const Icon = action.icon;
          return (
            <button
              key={i}
              type="button"
              disabled={isLoading}
              onClick={() => handleQuickAction(action.prompt)}
              className="text-xs px-2.5 py-1 rounded-full bg-zinc-900 hover:bg-emerald-500/20 text-zinc-300 hover:text-emerald-300 border border-white/10 hover:border-emerald-500/40 flex items-center gap-1.5 transition-all disabled:opacity-50"
            >
              <Icon className="w-3 h-3 text-emerald-400" />
              {action.label}
            </button>
          );
        })}
      </div>

      {/* Input Form */}
      <div className="p-4 bg-zinc-950/80 border-t border-white/5 backdrop-blur-xl relative z-10">
        <form onSubmit={handleSubmit} className="relative flex items-center">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask to explain concepts, algorithms, formulas, or steps in this video..."
            className="w-full bg-zinc-900 border border-white/10 rounded-full py-3 pl-4 pr-12 text-sm text-zinc-200 focus:outline-none focus:border-emerald-500/50 focus:ring-1 focus:ring-emerald-500/50 transition-all placeholder:text-zinc-500"
            disabled={isLoading}
          />
          <button
            type="submit"
            disabled={!input.trim() || isLoading}
            className="absolute right-2 p-2 rounded-full bg-emerald-500 hover:bg-emerald-400 text-black font-bold disabled:opacity-40 disabled:hover:bg-emerald-500 transition-colors shadow-md shadow-emerald-500/20"
          >
            <Send className="w-4 h-4" />
          </button>
        </form>
      </div>
    </div>
  );
}
