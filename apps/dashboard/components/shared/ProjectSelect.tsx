'use client';
import { Listbox, ListboxButton, ListboxOption, ListboxOptions } from '@headlessui/react';
import { Check, ChevronDown, Target } from 'lucide-react';

// Shared project dropdown used across all (demo) pages. Replaces the native
// <select> so the open menu is styled consistently with the rest of the UI.
export function ProjectSelect({
  value,
  onChange,
  projects,
  allLabel = 'All Projects',
  className = '',
}: {
  value: string;
  onChange: (p: string) => void;
  projects: string[];
  allLabel?: string;
  className?: string;
}) {
  const options = ['', ...projects];
  return (
    <Listbox value={value} onChange={onChange}>
      <div className={`relative ${className}`}>
        <ListboxButton
          aria-label="Project"
          className="inline-flex h-8 min-w-[160px] items-center gap-2 rounded-lg border border-slate-200 bg-white pl-3 pr-2.5 text-xs font-medium text-slate-700 shadow-sm transition-colors duration-150 hover:border-slate-300 focus:outline-none data-[focus]:ring-2 data-[focus]:ring-blue-300/70 data-[open]:border-blue-300 data-[open]:ring-2 data-[open]:ring-blue-300/40 cursor-pointer"
        >
          <Target size={13} className="text-slate-400 flex-shrink-0" />
          <span className="truncate flex-1 text-left">{value || allLabel}</span>
          <ChevronDown size={13} className="text-slate-400 flex-shrink-0 transition-transform duration-150 data-[open]:rotate-180" />
        </ListboxButton>
        <ListboxOptions
          anchor="bottom start"
          className="z-50 mt-1 w-[var(--button-width)] min-w-[180px] rounded-lg border border-slate-200 bg-white p-1 shadow-lg shadow-slate-200/60 focus:outline-none [--anchor-gap:4px]"
        >
          {options.map(p => (
            <ListboxOption
              key={p || '__all__'}
              value={p}
              className="flex items-center gap-2 rounded-md px-2.5 py-1.5 text-xs text-slate-600 cursor-pointer select-none data-[focus]:bg-slate-50 data-[selected]:text-slate-900 data-[selected]:font-semibold"
            >
              {({ selected }) => (
                <>
                  <span className="truncate flex-1">{p || allLabel}</span>
                  {selected && <Check size={13} className="text-cyan-500 flex-shrink-0" />}
                </>
              )}
            </ListboxOption>
          ))}
        </ListboxOptions>
      </div>
    </Listbox>
  );
}
