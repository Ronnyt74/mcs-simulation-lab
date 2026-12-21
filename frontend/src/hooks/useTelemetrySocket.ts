"use client";

import { useEffect } from "react";
import { backendWsUrl, type Command, type ServerMessage, type TeamMessage, type TeamRole } from "@/lib/telemetry";
import { waveforms } from "@/lib/waveformBuffer";
import { restoreMe, useSimStore } from "@/store/useSimStore";

/** Numerics refresh rate. Bedside monitors update numbers ~1-4 Hz; waveforms are unaffected. */
const READOUT_INTERVAL_MS = 250;

/**
 * Connects to /ws/room/{roomId}, writes 30 Hz waveform samples straight into the shared ring
 * buffers (no React state), throttles discrete readouts into the Zustand store, and installs a
 * command sender. Reconnects with backoff.
 */
export function useTelemetrySocket(roomId: string, scenario?: string): void {
  useEffect(() => {
    restoreMe(); // saved name / role before the first hello, so the roster is right from the start
    const store = useSimStore.getState();
    let ws: WebSocket | null = null;
    let closed = false;
    let retry = 0;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let lastReadout = 0;
    let seq = 0;
    let lastResulted = -1;
    // Central-lab results arrive later: refetch the room's lab list whenever the resulted count changes.
    const refreshLabs = async () => {
      try {
        const res = await fetch(`/api/rooms/${encodeURIComponent(roomId)}/labs`);
        if (res.ok) store._setLabs(await res.json());
      } catch {}
    };

    let lastCxr = -1;
    let lastEcg = -1;
    const refreshEcg = async () => {
      try {
        const res = await fetch(`/api/rooms/${encodeURIComponent(roomId)}/ecg`);
        if (res.ok) store._setEcg(await res.json());
      } catch {
        /* next change retries */
      }
    };
    let tickHz = 30;
    const refreshCxr = async () => {
      try {
        const res = await fetch(`/api/rooms/${encodeURIComponent(roomId)}/cxr`);
        if (res.ok) store._setCxr(await res.json());
      } catch {}
    };

    // Join the room roster with my name and role, and again whenever they change.
    let lastHello = "";
    const sayHello = () => {
      const { me } = useSimStore.getState();
      if (!ws || ws.readyState !== WebSocket.OPEN || me.role === "system" || me.kind !== "human") return;
      const role = me.role as TeamRole;
      const key = `${me.name}|${role}|${ws.url}`;
      if (key === lastHello) return;
      lastHello = key;
      ws.send(JSON.stringify({ team: { type: "hello", name: me.name.trim() || "Clinician", role } }));
    };
    let helloTimer: ReturnType<typeof setTimeout> | undefined;
    const unsubMe = useSimStore.subscribe((s, prev) => {
      if (s.me === prev.me) return;
      clearTimeout(helloTimer);
      helloTimer = setTimeout(sayHello, 400); // debounce typing in the name box
    });

    const connect = () => {
      lastHello = "";
      store._setStatus("connecting");
      ws = new WebSocket(backendWsUrl(roomId, scenario));

      ws.onopen = () => {
        retry = 0;
        store._setStatus("open");
        store._setSender((cmd: Command) => {
          if (!ws || ws.readyState !== WebSocket.OPEN) return null;
          const requestId = `${Date.now().toString(36)}-${++seq}`;
          ws.send(JSON.stringify({ request_id: requestId, command: cmd, actor: useSimStore.getState().me }));
          return requestId;
        });
        store._setTeamSender((msg: TeamMessage) => {
          if (!ws || ws.readyState !== WebSocket.OPEN) return null;
          const requestId = `t${Date.now().toString(36)}-${++seq}`;
          ws.send(JSON.stringify({ request_id: requestId, team: msg }));
          return requestId;
        });
        sayHello();
      };

      ws.onmessage = (ev: MessageEvent<string>) => {
        const msg = JSON.parse(ev.data) as ServerMessage;
        switch (msg.type) {
          case "tick": {
            const { waveforms: w, ...readouts } = msg.frame;
            waveforms.push(
              {
                ecg: w.ecg,
                abp: w.abp,
                pap: w.pap,
                cvp: w.cvp,
                lvp: w.lvp,
                placement: w.impella_placement_signal,
                motor: w.impella_motor_current,
                balloon: w.iabp_balloon_pressure,
                bvol: w.iabp_balloon_volume,
                hm3flow: w.hm3_flow,
                hm3power: w.hm3_power,
                lvv: w.lv_volume,
                rvv: w.rv_volume,
                rvp: w.rv_pressure,
                aof: w.aortic_flow,
                paw: w.paw,
                vflow: w.vent_flow,
                vvol: w.vent_volume,
                mvf: w.mitral_flow,
                rav: w.ra_volume,
                lav: w.la_volume,
                tvf: w.tricuspid_flow,
                pvf: w.pulmonic_flow,
                lap: w.la_pressure,
                aop: w.aortic_root_pressure,
                mrf: w.mitral_regurgitant_flow,
                pvin: w.pulmonary_vein_flow,
                svin: w.systemic_vein_flow,
                vsdf: w.vsd_flow,
                lvdev: w.lv_device_flow,
                rpplace: w.impella_rp_placement_signal,
                rpmotor: w.impella_rp_motor_current,
                rvadflow: w.rvad_flow,
                tlvadflow: w.temp_lvad_flow,
              },
              w.sample_rate_hz,
            );
            if (readouts.pv_loop) store._setPvLoop(readouts.pv_loop); // once per beat, not per tick
            const resulted = readouts.labs?.resulted_count ?? 0;
            if (resulted !== lastResulted) {
              lastResulted = resulted;
              void refreshLabs();
            }
            const films = (readouts.cxr_resulted ?? 0) * 100 + (readouts.cxr_pending ?? 0);
            if (films !== lastCxr) {
              lastCxr = films;
              void refreshCxr();
            }
            const ekgs = (readouts.ecg_resulted ?? 0) * 100 + (readouts.ecg_pending ?? 0);
            if (ekgs !== lastEcg) {
              lastEcg = ekgs;
              void refreshEcg();
            }
            const now = performance.now();
            if (now - lastReadout >= READOUT_INTERVAL_MS) {
              lastReadout = now;
              store._setReadouts(readouts);
              store._setCaseTime(msg.tick / tickHz);
            }
            break;
          }
          case "welcome":
            waveforms.reset();
            store._clearRoomData();
            lastResulted = -1;
            lastCxr = -1;
            lastEcg = -1;
            store._setWelcome(msg.room_id, msg.scenario_title, msg.cast);
            store._setTimeline(msg.timeline ?? []);
            store._setPaused(msg.paused ?? false);
            tickHz = msg.tick_hz || 30;
            store._setCaseTime(msg.tick / tickHz);
            break;
          case "room_state":
            store._setPaused(msg.paused);
            break;
          case "team_state":
            store._setTeamState(msg);
            break;
          case "rtc":
            useSimStore.getState().rtcListener?.(msg.from_member, msg.data);
            break;
          case "team_ack":
            break;
          case "timeline":
            store._addTimeline(msg.entry);
            break;
          case "ack":
            store._setReply(msg.request_id, { ok: true, text: `${msg.command_type} applied`, at: Date.now() });
            if (msg.result && "panel" in msg.result) store._upsertLab(msg.result);
            else if (msg.result && "ph" in msg.result) store._addBloodGas(msg.result);
            break;
          case "error":
            store._setReply(msg.request_id, { ok: false, text: msg.detail, at: Date.now() });
            break;
        }
      };

      ws.onclose = () => {
        store._setSender(null);
        store._setTeamSender(null);
        store._setTeamState({ members: [], orders: [], callouts: [], you: null });
        useSimStore.setState({ myMemberId: null });
        if (closed) return;
        store._setStatus("closed");
        retryTimer = setTimeout(connect, Math.min(10_000, 500 * 2 ** retry++));
      };
    };

    connect();
    return () => {
      closed = true;
      clearTimeout(retryTimer);
      clearTimeout(helloTimer);
      unsubMe();
      store._setSender(null);
      store._setTeamSender(null);
      ws?.close();
    };
  }, [roomId, scenario]);
}
