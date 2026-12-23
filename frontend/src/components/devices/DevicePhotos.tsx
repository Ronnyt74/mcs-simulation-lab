"use client";

import { useRef, useState } from "react";
import { LICENSE_URL, type DevicePhoto } from "@/lib/devicePhotos";

const src = (p: DevicePhoto) => `/devices/${p.file}.jpg`;

function Credit({ p }: { p: DevicePhoto }) {
  const link = "underline decoration-white/25 underline-offset-2 hover:text-white";
  return (
    <p className="mt-1.5 text-xs text-white/50">
      Photo: <a className={link} href={`https://doi.org/${p.credit.doi}`} target="_blank" rel="noreferrer">{p.credit.by} {p.credit.journal}</a>,{" "}
      <a className={link} href={LICENSE_URL[p.credit.license]} target="_blank" rel="noreferrer">{p.credit.license}</a>
      {p.changes && `, ${p.changes}`}
    </p>
  );
}

/** Real photographs of the device, each with its credit. Click one to enlarge it. */
export default function DevicePhotos({ name, photos }: { name: string; photos: DevicePhoto[] }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState<DevicePhoto | null>(null);
  if (!photos.length) return null;
  return (
    <div className="mt-6">
      <h3 className="text-sm font-semibold text-white">What it looks like</h3>
      <ul className="mt-3 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {photos.map((p) => (
          <li key={p.file}>
            <button
              type="button"
              aria-label={`Enlarge photo: ${p.alt}`}
              onClick={() => { setOpen(p); dialog.current?.showModal(); }}
              className="block w-full cursor-zoom-in overflow-hidden rounded-xl border border-white/10 bg-black hover:border-sky-400/60"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={src(p)} alt={p.alt} width={p.width} height={p.height} loading="lazy" className="aspect-[4/3] w-full object-contain" />
            </button>
            <p className="mt-2 text-sm leading-relaxed text-white/75">{p.caption}</p>
            <Credit p={p} />
          </li>
        ))}
      </ul>
      <dialog
        ref={dialog}
        aria-label={`${name}: enlarged photo`}
        onClose={() => setOpen(null)}
        onClick={(e) => { if (e.target === e.currentTarget) dialog.current?.close(); }}
        className="m-auto w-[min(92vw,900px)] rounded-2xl border border-white/15 bg-[#0f1216] p-0 text-white backdrop:bg-black/80"
      >
        {open && (
          <div className="p-4">
            <div className="mb-3 flex justify-end">
              <button type="button" onClick={() => dialog.current?.close()} className="rounded-lg border border-white/20 px-3 py-1.5 text-sm hover:bg-white/10">Close</button>
            </div>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={src(open)} alt={open.alt} width={open.width} height={open.height} className="mx-auto h-auto max-h-[62vh] w-full object-contain" />
            <p className="mt-3 text-sm leading-relaxed text-white/80">{open.caption}</p>
            <Credit p={open} />
          </div>
        )}
      </dialog>
    </div>
  );
}
