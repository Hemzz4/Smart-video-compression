import React, { useState } from 'react';
import { Link } from 'lucide-react';

export default function UrlInput({ onSubmit, disabled }) {
  const [url, setUrl] = useState('');

  const handleSubmit = (e) => {
    e.preventDefault();

    if (url && !disabled) {
      onSubmit(url);
    }
  };

  return (
    <div className="flex flex-col h-full justify-between">
      <form onSubmit={handleSubmit} className="flex flex-col flex-grow">
        <div className="flex flex-col space-y-4 mb-4">
          <label className="text-sm text-zinc-400">
            Paste YouTube or direct video URL
          </label>

          <div className="relative">
            <div className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none">
              <Link className="w-5 h-5 text-zinc-500" />
            </div>

            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              disabled={disabled}
              className="bg-zinc-800 border border-zinc-700 text-zinc-200 text-sm rounded-lg focus:ring-indigo-500 focus:border-indigo-500 block w-full pl-10 p-3"
              placeholder="https://..."
              required
            />
          </div>
        </div>

        <div className="flex items-center text-xs text-zinc-500 mb-6 space-x-2">
          <Link className="w-4 h-4" />
          <span>Supports YouTube, Vimeo, and direct video links</span>
        </div>

        <div className="mt-auto">
          <button
            type="submit"
            disabled={!url || disabled}
            className="w-full bg-indigo-600 hover:bg-indigo-500 disabled:bg-zinc-700 disabled:text-zinc-500 text-white py-3 rounded-lg font-medium transition-colors"
          >
            {disabled ? 'Importing Video...' : 'Import Video'}
          </button>
        </div>
      </form>
    </div>
  );
}