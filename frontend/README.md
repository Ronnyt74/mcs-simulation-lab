# Frontend

Next.js (App Router) + TypeScript + Tailwind CSS + Zustand.

```bash
# terminal 1 - backend
cd backend && pip install -r requirements.txt && uvicorn app.main:app --port 8000
# terminal 2 - frontend
cd frontend && npm install && npm run dev
# open http://localhost:3000  (optional: ?room=demo&scenario=ecpella_shock)
```

Set `NEXT_PUBLIC_BACKEND_WS_URL` (see `.env.example`) if the backend is not on `ws://<page host>:8000`.

## How rendering stays smooth
- `src/hooks/useTelemetrySocket.ts` writes the 30 Hz waveform samples straight into mutable ring
  buffers (`src/lib/waveformBuffer.ts`). No React state is touched per tick.
- `src/components/monitors/WaveformCanvas.tsx` draws the sweeping erase-bar traces in its own
  `requestAnimationFrame` loop, reading those buffers. React renders it once.
- Numerics, alarms and console readouts go through the Zustand store (`src/store/useSimStore.ts`)
  throttled to 4 Hz, like a real monitor's numeric refresh.
- Command dispatchers (`giveBolus`, `setInfusion`, `setEcmo`, `setImpellaPLevel`, `send`) live on the store.
