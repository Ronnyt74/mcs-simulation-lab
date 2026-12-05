// TypeScript mirror of backend/app/models/telemetry.py and commands.py (keep in sync).

export type AlarmPriority = "high" | "medium" | "advisory";

export interface Alarm {
  code: string;
  message: string;
  priority: AlarmPriority;
  source: string;
}

export interface Vitals {
  heart_rate: number;
  systolic_bp: number;
  diastolic_bp: number;
  mean_arterial_pressure: number;
  pa_systolic: number;
  pa_diastolic: number;
  pa_mean: number;
  cvp: number;
  pcwp: number;
  spo2: number;
  spo2_lower_body: number;
  svo2: number;
  cardiac_output_lpm: number;
  lvef_percent: number;
}

export interface ECMOStatus {
  mode: string;
  rpm: number;
  flow_lpm: number;
  sweep_lpm: number;
  fio2: number;
  clamped: boolean;
  p_ven: number;
  p_int: number;
  p_art: number;
  transmembrane_pressure: number;
}

export interface ImpellaStatus {
  model: string;
  p_level: number;
  flow_lpm: number;
  position: string;
  motor_current_ma: number;
  suction: boolean;
  purge_flow_ml_hr: number;
  purge_pressure_mmhg: number;
}

export interface WaveformChunk {
  sample_rate_hz: number;
  ecg: number[];
  abp: number[];
  pap: number[];
  cvp: number[];
  lvp: number[];
  impella_motor_current: number[] | null;
  impella_placement_signal: number[] | null;
}

export interface TelemetryFrame {
  sim_time_s: number;
  beat_index: number;
  vitals: Vitals | null;
  ecmo: ECMOStatus | null;
  impella: ImpellaStatus | null;
  infusions: Record<string, number>;
  alarms: Alarm[];
  waveforms: WaveformChunk;
}

export type ServerMessage =
  | { type: "welcome"; room_id: string; scenario_id: string; scenario_title: string; tick_hz: number; tick: number }
  | { type: "tick"; room_id: string; tick: number; frame: TelemetryFrame }
  | { type: "ack"; request_id: string | null; command_type: string; applied_at_tick: number }
  | { type: "error"; request_id: string | null; detail: string };

export type Drug = "norepinephrine" | "dobutamine";

export type Command =
  | { type: "administer_bolus"; fluid: "crystalloid" | "prbc" | "albumin"; ml: number }
  | { type: "set_infusion"; drug: Drug; rate_mcg_kg_min: number }
  | { type: "set_ecmo"; rpm?: number; sweep_lpm?: number; fio2?: number; clamped?: boolean }
  | { type: "insert_impella"; model: "CP" | "5.5"; p_level: number }
  | { type: "set_impella"; p_level?: number; position?: "correct" | "inlet_against_wall" | "too_deep" | "in_aorta" }
  | { type: "set_impella_purge"; action?: "flush" | "replace_cassette"; dextrose_percent?: 5 | 10 | 20 };

export const DRUG_LIMITS: Record<Drug, { max: number; step: number; label: string }> = {
  norepinephrine: { max: 1, step: 0.01, label: "Norepinephrine" },
  dobutamine: { max: 20, step: 0.5, label: "Dobutamine" },
};

export function backendWsUrl(roomId: string, scenario?: string): string {
  const base =
    process.env.NEXT_PUBLIC_BACKEND_WS_URL ??
    (typeof window !== "undefined"
      ? `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.hostname}:8000`
      : "ws://localhost:8000");
  const q = scenario ? `?scenario=${encodeURIComponent(scenario)}` : "";
  return `${base}/ws/room/${encodeURIComponent(roomId)}${q}`;
}
