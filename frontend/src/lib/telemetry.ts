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
  /** Total systemic flow (native + devices), L/min. */
  cardiac_output_lpm: number;
  /** Total systemic flow / BSA, L/min/m². */
  cardiac_index?: number;
  /** 80·(MAP − CVP) / total systemic flow, dyn·s·cm⁻⁵. */
  svr?: number;
  /** Aortic-valve (native) output only, L/min. */
  native_cardiac_output_lpm?: number;
  lvef_percent: number;
  rhythm?: "sinus" | "afib_rvr" | "vtach" | "complete_heart_block" | "junctional";
  /** The last ventricular beat was paced. */
  paced?: boolean;
}

export interface Hemodynamics {
  heart_rate: number;
  systolic_bp: number;
  diastolic_bp: number;
  mean_arterial_pressure: number;
  pulse_pressure: number;
  cvp: number;
  pcwp: number;
  lvedp: number;
  lvedv: number;
  lvesv: number;
  lv_ejection_fraction: number;
  native_cardiac_output: number;
  rv_output: number;
  total_systemic_flow: number;
  aortic_valve_open_ms: number;
  aortic_valve_closed: boolean;
  lv_stasis: boolean;
  /** Share of recent beats that opened the aortic valve, 0..1. */
  aortic_valve_opening_ratio?: number;
  /** Spontaneous echo contrast in the LV, 0..1. */
  lv_smoke?: number;
  /** Ventricular septal defect size, 0 (none) .. 1. */
  vsd_severity?: number;
}

export interface Ventilator {
  fio2: number;
  peep: number;
  compliance_ml_cmh2o?: number;
  plateau_pressure?: number | null;
  mode: "VC" | "PC";
  set_rate: number;
  measured_rate: number;
  set_tidal_volume_ml: number;
  inspiratory_pressure: number;
  ti_s: number;
  ie_ratio: string;
  ett_id_mm: number;
  atc_percent: number;
  airway_resistance?: number | null;
  peak_pressure?: number | null;
  mean_pressure?: number | null;
  total_peep?: number | null;
  auto_peep?: number | null;
  exhaled_tidal_volume_ml?: number | null;
  minute_ventilation_lpm?: number | null;
  peak_flow_lpm?: number | null;
  static_compliance?: number | null;
  dynamic_compliance?: number | null;
  resistance?: number | null;
  driving_pressure?: number | null;
  peak_tracheal_pressure?: number | null;
  disconnected: boolean;
  ett_obstruction: number;
  /** False for a spontaneously breathing patient: no ventilator is shown until intubation. */
  intubated?: boolean;
  bronchodilator_remaining_s?: number;
}

export interface VentChanges {
  mode?: "VC" | "PC";
  rate?: number;
  tidal_volume_ml?: number;
  inspiratory_pressure?: number;
  ti_s?: number;
  peep?: number;
  fio2?: number;
  ett_id_mm?: number;
  atc_percent?: number;
  reconnect?: boolean;
  suction_ett?: boolean;
  bronchodilator?: boolean;
  intubate?: boolean;
}

export type AbgSite = "right_radial" | "left_radial" | "femoral";

export interface BloodGas {
  site: AbgSite;
  sim_time_s: number;
  ph: number;
  paco2: number;
  pao2: number;
  sao2: number;
  hco3: number;
  base_excess: number;
  lactate: number;
}

export type VentSite = "lv_apex" | "rspv_lv" | "la" | "pa";

/** Surgical LV / LA / PA vent Y-connected into the VA-ECMO venous line. */
export interface SurgicalVentStatus {
  site: VentSite;
  site_label: string;
  chamber: "lv" | "la" | "pa";
  size_fr: number;
  /** Adjustable vent clamp opening, % (0 = clamped). */
  open_pct: number;
  flow_lpm: number;
  flow_min_lpm: number;
  flow_max_lpm: number;
  /** Vent line pressure near the Y-connector, mmHg. */
  line_pressure: number;
  suction: boolean;
  /** Ground-truth clot burden 0-1 (instructor / debrief; not shown on the console). */
  thrombus: number;
  inserting_s: number | null;
  revision_s: number | null;
  air_entrained_events: number;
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
  oxygenator_efficiency?: number;
  recirculation_fraction?: number;
  return_site?: "femoral" | "axillary" | "central";
  venous_return_fraction: number;
  /** Oxygenators in the circuit (2 = parallel pair, flow split between them). */
  oxygenator_count?: number;
  /** Rated blood flow of one oxygenator, L/min. */
  rated_flow_lpm?: number;
  /** Blood flow through each oxygenator, L/min. */
  flow_per_oxygenator_lpm?: number;
  /** Off-pump circuit procedure in progress: oxygenator exchange or splicing a second oxygenator. */
  exchange_kind?: "exchange" | "splice" | "cannula" | null;
  /** Surgical LV/LA/PA vent joined to the venous line, if placed. */
  surgical_vent?: SurgicalVentStatus | null;
  /** Cannulae, circuit nodes and the aortic mixing zone (patient & circuit map). */
  circuit?: ECMOCircuitMap | null;
}

export type EcmoCircuitActionName = "exchange_oxygenator" | "deair_circuit" | "add_parallel_oxygenator" | "remove_parallel_oxygenator" | "check_gas_supply";

export type CannulaConfiguration = "VA_Femoral" | "VA_Central" | "V_AV_Hybrid" | "VV_Fem_Jugular" | "VV_Fem_Fem" | "VV_Dual_Lumen";

/** A cannula change being carried out: the new cannula goes in with the pump running, then the lines are clamped. */
export interface CannulaProcedureOut {
  kind: string;
  label: string;
  phase: "placing" | "off_pump";
  remaining_s: number;
}

export type CannulaRole = "drainage" | "return" | "second_drainage" | "dual_lumen" | "dpc";
export type CannulaSiteKey = "r_fem_vein" | "l_fem_vein" | "rij" | "ra" | "l_fem_art" | "r_fem_art" | "r_axillary" | "aorta";
export interface ChangeCannulaArgs {
  action: "exchange" | "add" | "remove" | "cancel";
  cannula?: CannulaRole;
  site?: CannulaSiteKey | null;
  size_fr?: number | null;
  with_dpc?: boolean;
}

export interface CannulaOut {
  site: string;
  size_fr: number;
  tip: string;
  /** From the intended tip position; + advanced, - pulled back. */
  depth_offset_cm: number;
}

export interface CannulaeOut {
  configuration: CannulaConfiguration;
  drainage: CannulaOut;
  /** Second drainage cannula joined to the venous line with a Y. */
  drainage2?: CannulaOut | null;
  ret: CannulaOut;
  dpc: { present: boolean; size_fr: number; patent: boolean } | null;
  drainage_max_flow_lpm: number;
  tip_separation_cm: number | null;
  limb_nirs: number | null;
  vent_limb: "v_av" | "impella" | "surgical" | null;
  vent_limb_flow_lpm: number | null;
  /** Surgical vent site when vent_limb is "surgical". */
  vent_site?: VentSite | null;
  /** Cannula change in progress. */
  procedure?: CannulaProcedureOut | null;
}

export interface CircuitNodes {
  venous_p: number;
  venous_so2: number | null;
  chatter: boolean;
  pump_rpm: number;
  pump_flow_lpm: number;
  cavitation: boolean;
  air: boolean;
  p_int: number;
  p_post: number;
  delta_p: number;
  post_so2: number | null;
  clot: boolean;
  exchange_remaining_s: number;
  p_art: number;
  return_so2: number | null;
}

export interface MixingZone {
  /** 0 = aortic root, 1 = iliac bifurcation. */
  position: number;
  label: string;
  native_fraction: number;
  native_so2: number;
  circuit_so2: number | null;
  native_perfused: string[];
}

export interface CRRTLimb {
  state: string;
  modality: string;
  blood_flow_lpm: number;
  p_access: number;
  p_return: number;
  access_node: "post_oxygenator";
  return_node: "pre_oxygenator";
  alarm: boolean;
}

export interface ECMOCircuitMap {
  cannulae: CannulaeOut;
  nodes: CircuitNodes;
  mixing: MixingZone | null;
  crrt?: CRRTLimb | null;
  upper_body_so2: number;
  lower_body_so2: number;
  mixed_venous_so2: number;
}

export interface ImpellaStatus {
  model: string;
  p_level: number;
  rpm: number;
  flow_lpm: number;
  flow_min_lpm: number;
  flow_max_lpm: number;
  position: string;
  motor_current_ma: number;
  motor_current_min_ma: number;
  motor_current_max_ma: number;
  placement_signal_systolic: number;
  placement_signal_diastolic: number;
  suction: boolean;
  purge_flow_ml_hr: number;
  purge_pressure_mmhg: number;
  purge_dextrose_percent: number;
}

export interface IABPStatus {
  pumping: boolean;
  ratio: number;
  trigger: "ecg" | "pressure";
  trigger_lost: boolean;
  augmentation_pct: number;
  /** Console detected helium loss and stopped pumping (latched until the balloon is removed). */
  gas_loss: boolean;
  /** Ground truth for debriefing; not shown on the console. */
  retrograde_coronary_flow_risk: boolean;
  dicrotic_notch: number | null;
  inflate_offset_ms: number;
  deflate_offset_ms: number;
  balloon_volume_ml: number;
  nominal_volume_ml: number;
  helium_volume_ml: number;
  /** Ground truth for debriefing; consoles must not display it (trainees read the waveform). */
  timing: string;
  diastolic_augmentation: number | null;
  assisted_systole: number | null;
  unassisted_systole: number | null;
  assisted_aortic_end_diastolic: number | null;
  unassisted_aortic_end_diastolic: number | null;
  /** Blood tracking back along the shuttle-gas line: balloon rupture. */
  blood_in_gas_line: boolean;
  /** Where the catheter sits: correct, proximal (arch) or distal (visceral segment). */
  position: "correct" | "proximal" | "distal";
  /** Change in insertion depth at the skin, cm (positive = further in). */
  depth_change_cm: number;
  /** Left radial pulse on examination (a proximal balloon obstructs the left subclavian). */
  left_radial_pulse: "normal" | "diminished";
}

export interface HM3RampRow {
  rpm: number;
  flow_lpm: number;
  pulsatility_index: number;
  power_w: number;
  map_mmhg: number;
  lvedd_cm: number;
  aortic_valve_open_ms: number;
  septum: string;
  suction: boolean;
}

export interface HM3Ramp {
  state: "running" | "complete" | "stopped_suction" | "aborted";
  step: number;
  steps: number;
  target_rpm: number | null;
  rows: HM3RampRow[];
  interpretation: string | null;
}

export interface HeartMate3Status {
  speed_set_rpm: number;
  speed_rpm: number;
  /** True pump flow (engine ground truth). */
  flow_lpm: number;
  /** The flow the controller displays: derived from motor power and speed, so friction from a
   *  thrombosed rotor or an obstructed graft is read as flow and the number can over-read. */
  estimated_flow_lpm?: number | null;
  pulsatility_index: number;
  power_w: number;
  suction_events: number;
  artificial_pulse: boolean;
  low_speed_limit_rpm: number;
  low_flow_alarm_lpm: number;
  pi_event: boolean;
  driveline_connected: boolean;
  power_source: "mains" | "batteries";
  battery_pct: number;
  ramp: HM3Ramp | null;
}

/** Temporary extracorporeal centrifugal VAD (RVAD: RA -> PA dual-lumen; LVAD: LA / LV apex -> aorta). */
export interface TemporaryVADStatus {
  config: "RVAD" | "LVAD";
  cannula: string;
  inflow_site: "ra" | "la" | "lv";
  speed_set_rpm: number;
  speed_rpm: number;
  flow_lpm: number;
  flow_min_lpm: number;
  flow_max_lpm: number;
  inlet_pressure_mmhg: number;
  outlet_pressure_mmhg: number;
  low_flow_alarm_lpm: number;
  chatter: boolean;
  suction_events: number;
  position: "correct" | "outlet_in_rv";
  powered: boolean;
  hand_crank: boolean;
  thrombus: number;
  oxygenator?: boolean;
  sweep_lpm?: number | null;
  fio2?: number | null;
  pre_membrane_pressure_mmhg?: number | null;
  post_membrane_pressure_mmhg?: number | null;
  transmembrane_pressure_mmhg?: number | null;
  oxygenator_exchange_remaining_s?: number | null;
  pre_oxygenator_saturation?: number | null;
  post_oxygenator_saturation?: number | null;
  outflow_site?: "pa" | "aorta" | "femoral";
  percutaneous?: PercutaneousLvadStatus | null;
}

/** Percutaneous transseptal LA -> femoral artery centrifugal VAD (cannula LA_FA_Transseptal). */
export interface PercutaneousLvadStatus {
  inflow_position: "la" | "partial_ra" | "ra";
  reposition_remaining_s?: number | null;
  arterial_cannula_fr: number;
  transseptal_cannula_fr: number;
  distal_perfusion: boolean;
  limb_nirs: number;
  infusate_rate_set_ml_h: number;
  infusate_rate_ml_h: number;
  infusate_pressure_mmhg: number;
  infusate_bag_ml: number;
  seal_at_risk: boolean;
  inflow_saturation?: number | null;
  ra_shunt_lpm: number;
}

export interface TemporaryVadChanges {
  speed_rpm?: number;
  low_flow_alarm_lpm?: number;
  hand_crank?: boolean;
  restore_power?: boolean;
  reposition?: boolean;
  oxygenator?: boolean;
  sweep_lpm?: number;
  fio2?: number;
  exchange_oxygenator?: boolean;
  distal_perfusion?: boolean;
  infusate_rate_ml_h?: number;
  infusate_action?: "clear_line" | "change_bag";
}

export type ImpellaDevice = "impella" | "impella_rp";

export interface Oxygenation {
  spo2_right_radial: number;
  spo2_lower_body: number;
  pao2_right_radial: number;
  pao2_lower_body: number;
  paco2: number;
  svo2: number;
  pre_oxygenator_saturation: number | null;
  post_oxygenator_saturation: number | null;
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
  iabp_balloon_volume: number[] | null;
  iabp_balloon_pressure: number[] | null;
  hm3_flow: number[] | null;
  hm3_power: number[] | null;
  impella_rp_motor_current?: number[] | null;
  impella_rp_placement_signal?: number[] | null;
  rvad_flow?: number[] | null;
  temp_lvad_flow?: number[] | null;
  lv_volume: number[];
  rv_volume: number[];
  rv_pressure: number[];
  aortic_flow: number[];
  mitral_flow: number[];
  ra_volume?: number[];
  la_volume?: number[];
  tricuspid_flow?: number[];
  pulmonic_flow?: number[];
  paw?: number[];
  vent_flow?: number[];
  vent_volume?: number[];
  la_pressure?: number[];
  aortic_root_pressure?: number[];
  mitral_regurgitant_flow?: number[];
  pulmonary_vein_flow?: number[];
  systemic_vein_flow?: number[];
  vsd_flow?: number[];
  lv_device_flow?: number[];
}

/** Lab-engine ground truth (instructor / debrief). Learners see only ordered results. */
export interface LabsLive {
  resulted_count: number;
  pending_count: number;
  do2i: number;
  vo2i: number;
  o2er: number;
  q_total: number;
  hgb: number;
  pfhb: number;
  platelets: number;
  anti_xa: number;
  act: number;
  potassium: number;
  creatinine: number;
  lactate: number;
}

export type LabPanel =
  | "abg_radial"
  | "abg_left_radial"
  | "abg_femoral"
  | "vbg"
  | "ecmo_circuit_gas"
  | "oxygen_transport"
  | "cbc"
  | "coags_act"
  | "hemolysis_bmp"
  | "cardiac_output_study"
  | "oximetry_run";

/** Derived CO / CI / SVR profile, recomputed every beat. On MCS, CI and SVR use TOTAL systemic flow. */
export interface HemodynamicProfile {
  bsa_m2: number;
  total_flow_lpm: number;
  cardiac_index: number;
  native_co_lpm: number;
  native_ci: number;
  device_flow_lpm: number;
  flow_sources: { native: number; impella: number; lvad: number; va_ecmo: number };
  pulmonary_flow_lpm: number;
  rv_device_flow_lpm: number;
  stroke_volume_ml: number;
  stroke_volume_index: number;
  native_stroke_volume_ml: number;
  svr: number;
  svri: number;
  pvr: number;
  pvr_wood: number;
  pvri: number;
  tpg: number;
  cpo_w: number;
  papi: number;
  rap_pcwp: number;
  flow_basis: "native" | "native_plus_devices";
  thermodilution: "reliable" | "caution" | "unreliable";
  thermodilution_note: string | null;
}

export type BloodProduct = "prbc" | "platelets" | "ffp" | "cryo";

export interface LabReport {
  id: number;
  panel: LabPanel;
  label: string;
  ordered_at_s: number;
  result_at_s: number;
  stat: boolean;
  status: "pending" | "resulted";
  /** Sampled at the draw; null until resulted. Keys depend on the panel. */
  values: Record<string, number | string | null | Record<string, number | string>> | null;
}

export type CrrtModality = "CVVH" | "CVVHD" | "CVVHDF" | "SCUF";
export type CrrtAnticoag = "none" | "systemic_heparin" | "regional_citrate";
export type CrrtAction =
  | "pause" | "resume" | "change_filter" | "clear_air" | "reverse_lines" | "reposition_catheter" | "stop_return_blood" | "stop_no_return";

export interface CRRTStatus {
  state: "priming" | "running" | "paused" | "clotted" | "changing_filter" | "stopped";
  pause_reason: string | null;
  state_remaining_s: number | null;
  access: "catheter" | "ecmo";
  modality: CrrtModality;
  blood_flow_set_ml_min: number;
  blood_flow_ml_min: number;
  dialysate_ml_h: number;
  replacement_ml_h: number;
  replacement_site: "pre" | "post";
  net_uf_ml_h: number;
  anticoagulation: CrrtAnticoag;
  effluent_ml_h: number;
  dose_ml_kg_h: number;
  clearance_ml_min: number;
  filtration_fraction: number;
  p_access: number;
  p_return: number;
  p_prefilter: number;
  p_effluent: number;
  tmp: number;
  filter_drop: number;
  clot: number;
  filter_hours: number;
  net_removed_ml: number;
  lines_reversed: boolean;
  air: boolean;
}

export interface RenalStatus {
  urine_ml_h: number;
  urine_ml_kg_h: number;
  urine_total_ml: number;
  intake_ml: number;
  output_ml: number;
  net_balance_ml: number;
  crrt_uf_total_ml: number;
  maintenance_ml_h: number;
  gfr_ml_min: number;
  renal_perfusion_pressure: number;
  intra_abdominal_pressure?: number;
  injury: number;
  diuretic_effect: number;
  urine_appearance?: string | null;
  time_scale: number;
  weight_kg?: number;
}

export interface CrrtSettings {
  modality?: CrrtModality;
  blood_flow_ml_min?: number;
  dialysate_ml_h?: number;
  replacement_ml_h?: number;
  replacement_site?: "pre" | "post";
  net_uf_ml_h?: number;
  anticoagulation?: CrrtAnticoag;
}

export interface CXRDevice {
  kind: string;
  label: string;
  tip: string;
  ok: boolean;
  offset_cm?: number | null;
  position?: string | null;
}

export interface CXRFindings {
  ctr: number;
  silhouette: "normal" | "enlarged" | "globular";
  oedema: number;
  ards: number;
  effusion_right: number;
  effusion_left: number;
  inflation: number;
  sex?: "M" | "F";
  devices: CXRDevice[];
  impression: string[];
}

export interface EchoWindow {
  quality: number;
  grade: "good" | "limited" | "poor";
  reasons: string[];
}

/** Bedside context for the transthoracic echo (GET /api/rooms/{id}/echo-context). */
export interface TTEContext {
  sex: "M" | "F";
  weight_kg: number;
  bmi: number;
  intubated: boolean;
  peep: number;
  sternotomy: boolean;
  thoracotomy: boolean;
  chest_tubes: string[];
  parasternal: EchoWindow;
  apical: EchoWindow;
  subcostal: EchoWindow;
  pericardial_cm: number;
  pericardial_clot: boolean;
  effusion_left: number;
  effusion_right: number;
}

export interface CXRStudy {
  id: number;
  ordered_at_s: number;
  result_at_s: number;
  resulted: boolean;
  findings: CXRFindings | null;
}

/** One wave of a 12-lead beat template: a cardiac dipole (x left, y inferior, z anterior; mV). */
export interface ECGComponent {
  t: number;
  w1: number;
  w2: number;
  v: [number, number, number];
  anchor: "onset" | "qt";
  t1?: number | null;
  qrs: boolean;
}

export interface ECGTemplate {
  comps: ECGComponent[];
  qrs_s: number;
  qt_k: number;
  qt_extra_s: number;
}

export interface ECGBeat {
  t: number;
  ch: "A" | "V";
  kind: string;
  rr: number;
  alt: boolean;
}

export interface ECGArtifact {
  kind: "lvad_emi" | "crrt_pump" | "muscle" | "wander";
  amp_mv: number;
  freq_hz: number;
  label: string;
}

export interface ECGTracing {
  duration_s: number;
  templates: Record<string, ECGTemplate>;
  beats: ECGBeat[];
  spikes: [number, "A" | "V"][];
  spike_mv: number;
  af_mv: number;
  alternans: number;
  artifacts: ECGArtifact[];
  seed: number;
}

export interface ECGMeasurements {
  vent_rate: number;
  atrial_rate: number | null;
  pr_ms: number | null;
  qrs_ms: number;
  qt_ms: number;
  qtc_ms: number;
  p_axis: number | null;
  qrs_axis: number;
  t_axis: number;
}

export interface ECGLeadMeasure {
  lead: string;
  st_mv: number;
  qrs_pp_mv: number;
  q_wave: boolean;
}

export interface ECGStudy {
  id: number;
  ordered_at_s: number;
  result_at_s: number;
  resulted: boolean;
  acquired_at_s?: number | null;
  tracing?: ECGTracing | null;
  measurements?: ECGMeasurements | null;
  leads?: ECGLeadMeasure[];
  rhythm?: string | null;
  impression?: string[];
}

export type PacingMode = "AAI" | "VVI" | "DDD" | "AOO" | "VOO" | "DOO";

/** Temporary pacemaker box (what the pulse generator shows; capture is read off the ECG). */
export interface PacemakerStatus {
  lead_type: "epicardial" | "transvenous";
  atrial_wires: boolean;
  mode: PacingMode;
  pacing_on: boolean;
  emergency: boolean;
  rate: number;
  a_output_ma: number;
  v_output_ma: number;
  a_sensitivity_mv: number;
  v_sensitivity_mv: number;
  av_delay_ms: number;
  upper_rate: number;
  battery_pct: number;
  placement_remaining_s: number;
  a_pace: boolean;
  v_pace: boolean;
  a_sense: boolean;
  v_sense: boolean;
  v_paced_percent: number;
  last_test: string | null;
}

export interface PacemakerChanges {
  mode?: PacingMode;
  rate?: number;
  a_output_ma?: number;
  v_output_ma?: number;
  a_sensitivity_mv?: number;
  v_sensitivity_mv?: number;
  av_delay_ms?: number;
  upper_rate?: number;
  pacing_on?: boolean;
}

export type PacemakerActionName = "threshold_test" | "sensing_test" | "emergency_pacing" | "change_battery" | "reconnect_cables" | "reposition_lead";

export interface PVLoop {
  chamber: "lv" | "rv";
  /** [volume mL, pressure mmHg], from end-diastole (QRS) round the loop. */
  points: [number, number][];
  edv: number;
  edp: number;
  esv: number;
  esp: number;
  stroke_volume: number;
  ejection_fraction: number;
  /** ESPVR slope (contractility), mmHg/mL, and its volume intercept. */
  ees: number;
  v0: number;
  /** Pericardial + intrathoracic pressure added to both relations. */
  p_ext: number;
  edpvr_a: number;
  edpvr_b: number;
  /** Effective arterial elastance ESP / SV (afterload). */
  ea: number | null;
  coupling: number | null;
  stroke_work_mmhg_ml: number;
  stroke_work_j: number;
  potential_energy_mmhg_ml: number;
  pva_mmhg_ml: number;
  efficiency: number | null;
  peak_pressure: number;
  valve_opened: boolean;
  i_valve_open: number | null;
  i_end_systole: number | null;
  i_valve_close: number | null;
  i_inflow_open: number | null;
}

export interface PVReference {
  label: string;
  lv: PVLoop | null;
  rv: PVLoop | null;
  at_s?: number | null;
}

export interface PVLoopSet {
  seq: number;
  lv: PVLoop;
  rv: PVLoop | null;
  case_start?: PVReference | null;
  normal?: PVReference | null;
}

export interface PVMetrics {
  lv_edv: number | null;
  lv_edp: number | null;
  lv_esv: number | null;
  lv_esp: number | null;
  lv_sv: number | null;
  lv_ees: number | null;
  lv_ea: number | null;
  lv_coupling: number | null;
  lv_sw_j: number | null;
  lv_pva: number | null;
  lv_efficiency: number | null;
  lv_valve_opened: boolean | null;
  rv_edv: number | null;
  rv_edp: number | null;
  rv_esv: number | null;
  rv_esp: number | null;
  rv_sv: number | null;
  rv_ees: number | null;
  rv_ea: number | null;
  rv_coupling: number | null;
  rv_sw_j: number | null;
}

export interface TelemetryFrame {
  sim_time_s: number;
  beat_index: number;
  vitals: Vitals | null;
  hemodynamics: Hemodynamics | null;
  oxygenation: Oxygenation;
  ecmo: ECMOStatus | null;
  impella: ImpellaStatus | null;
  iabp: IABPStatus | null;
  heartmate3: HeartMate3Status | null;
  impella_rp?: ImpellaStatus | null;
  rvad?: TemporaryVADStatus | null;
  temp_lvad?: TemporaryVADStatus | null;
  ventilator: Ventilator | null;
  infusions: Record<string, number>;
  alarms: Alarm[];
  waveforms: WaveformChunk;
  labs?: LabsLive | null;
  profile?: HemodynamicProfile | null;
  crrt?: CRRTStatus | null;
  renal?: RenalStatus | null;
  pacemaker?: PacemakerStatus | null;
  cxr_resulted?: number;
  cxr_pending?: number;
  ecg_lead?: string;
  ecg_resulted?: number;
  ecg_pending?: number;
  pv?: PVMetrics | null;
  /** Present only on the frame after a beat closes. */
  pv_loop?: PVLoopSet | null;
}

export type HumanRole = "attending" | "fellow" | "resident" | "perfusionist" | "app" | "nurse" | "instructor";
export type AiRole = "ai_perfusionist" | "ai_nurse" | "ai_rt";

export interface Actor {
  name: string;
  role: HumanRole | AiRole | "system";
  kind: "human" | "ai" | "system";
}

export type TimelineKind =
  | "order"
  | "readback"
  | "clarify"
  | "action"
  | "callout"
  | "result"
  | "speech"
  | "scenario"
  | "system"
  // person-to-person team communication
  | "team_order"
  | "team_status"
  | "team_callout"
  | "chat";

/** One line of the closed-loop order / event timeline (feeds the debrief). */
/** One AI-voiced teammate in this case (backend app/ai/cast.py): fixed per scenario. */
export interface CastMember {
  role: "ai_nurse" | "ai_perfusionist" | "ai_rt" | "attending" | "fellow" | "resident" | "app";
  name: string;
  first_name: string;
  gender: "female" | "male";
  title: string;
  openai_voice: string;
  gemini_voice: string;
  browser_voice_index: number;
  pitch: number;
  rate: number;
}

export interface CareTeamCast {
  scenario_id: string;
  members: Record<string, CastMember>;
}

/** Cast key for a timeline actor: AI roles directly, AI-voiced physician handoffs ("AI Fellow (handoff)") by name. */
export function castRoleFor(actor: { role: string; name: string; kind: string }): string | null {
  if (actor.role === "ai_nurse" || actor.role === "ai_perfusionist" || actor.role === "ai_rt") return actor.role;
  if (actor.kind !== "ai") return null;
  const m = /^ai (attending|fellow|resident|app)\b/i.exec(actor.name);
  return m ? m[1].toLowerCase() : null;
}

/** "Joanna · RN" for an AI teammate, "Dr Patel · Fellow" for a handoff; otherwise the actor's own name. */
export function castDisplayName(actor: { role: string; name: string; kind: string }, cast: CareTeamCast | null): string {
  const key = castRoleFor(actor);
  const m = key && cast ? cast.members[key] : undefined;
  return m ? `${m.name} · ${m.title}` : actor.name;
}

export interface TimelineEntry {
  seq: number;
  tick: number;
  sim_time_s: number;
  kind: TimelineKind;
  actor: Actor;
  text: string;
  channel: "voice" | "text" | "ui" | "ai" | "scenario" | "monitor" | "team";
  command: Record<string, unknown> | null;
  /** Addressee of a directed team order, message or voice line. */
  to?: Actor | null;
  /** Team order / callout id. */
  ref?: string | null;
  /** AI teammate's self-introduction spoken before the text ("This is Joanna, RN."). */
  intro?: string | null;
}

/** What an AI teammate actually says: introduction (if any) then the line. */
export function spokenText(e: { text: string; intro?: string | null }): string {
  return e.intro ? `${e.intro} ${e.text}` : e.text;
}

/* ---------------------------------------------------------------- team communication */
export type TeamRole = HumanRole;
export type VoiceTarget = "everyone" | "team" | "member";
export type OrderStatus = "sent" | "acknowledged" | "done" | "unable";

export const CALLOUTS = {
  map_low: "MAP below 60",
  suction: "Suction alarm",
  flow_drop: "Device flow dropping",
  arrhythmia: "New arrhythmia",
  desat: "Desaturating",
  bleeding: "Bleeding",
  need_help: "I need help at the bedside",
  cpr: "Pulseless: starting CPR",
} as const;
export type CalloutCode = keyof typeof CALLOUTS;

/** Seconds before an unacknowledged order turns red (matches the backend's ACK_TARGET_S). */
export const ACK_TARGET_S = 15;

export interface TeamMember {
  member_id: string;
  name: string;
  role: TeamRole;
  joined_s: number;
  talking: boolean;
  talk_target: VoiceTarget;
  talk_to: string | null;
}

export interface TeamOrder {
  order_id: string;
  from_member: string;
  from_actor: Actor;
  to_member: string;
  to_actor: Actor;
  text: string;
  status: OrderStatus;
  sent_s: number;
  acknowledged_s: number | null;
  done_s: number | null;
  unable_s: number | null;
  note: string | null;
}

export interface TeamCallout {
  callout_id: string;
  code: CalloutCode;
  label: string;
  from_member: string;
  from_actor: Actor;
  sent_s: number;
  answered_by: Actor | null;
  answered_s: number | null;
}

/** Client -> server team messages (sent as {request_id, team}). */
export type TeamMessage =
  | { type: "hello"; name: string; role: TeamRole }
  | { type: "talking"; on: boolean; target: VoiceTarget; to_member?: string | null }
  | { type: "order"; to_member: string; text: string }
  | { type: "order_status"; order_id: string; status: "acknowledged" | "done" | "unable"; note?: string | null }
  | { type: "chat"; text: string; to_member?: string | null }
  | { type: "callout"; code: CalloutCode }
  | { type: "callout_ack"; callout_id: string }
  | { type: "voice_line"; text: string; target: VoiceTarget; to_member?: string | null }
  | { type: "rtc"; to_member: string; data: RtcData };

export type RtcData = { sdp?: RTCSessionDescriptionInit; candidate?: RTCIceCandidateInit; bye?: boolean; ready?: boolean };

export type ServerMessage =
  | {
      type: "welcome";
      room_id: string;
      scenario_id: string;
      scenario_title: string;
      tick_hz: number;
      tick: number;
      timeline?: TimelineEntry[];
      paused?: boolean;
      cast?: CareTeamCast | null;
    }
  | { type: "room_state"; paused: boolean }
  | { type: "team_state"; room_id: string; members: TeamMember[]; orders: TeamOrder[]; callouts: TeamCallout[]; you: string | null }
  | { type: "rtc"; from_member: string; data: RtcData }
  | { type: "team_ack"; request_id: string | null; action: string; ref: string | null }
  | { type: "timeline"; room_id: string; entry: TimelineEntry }
  | { type: "tick"; room_id: string; tick: number; frame: TelemetryFrame }
  | { type: "ack"; request_id: string | null; command_type: string; applied_at_tick: number; result?: BloodGas | LabReport | PacemakerStatus | null }
  | { type: "error"; request_id: string | null; detail: string };

export type RemovableDevice = "iabp" | "impella" | "impella_rp" | "rvad" | "temp_lvad" | "pacemaker" | "lv_vent" | "ecmo";

export type Drug =
  | "norepinephrine" | "dobutamine" | "epinephrine" | "dopamine" | "vasopressin" | "milrinone" | "esmolol" | "inhaled_nitric_oxide"
  | "nicardipine" | "furosemide" | "methylene_blue" | "heparin" | "bivalirudin";

/** Drugs given as a dose over minutes rather than titrated as a drip. */
export type DoseDrug = "methylene_blue" | "hydroxocobalamin";

export type BedsideCareAction =
  | "fever_control" | "deepen_sedation" | "neuromuscular_blockade" | "measure_bladder_pressure" | "abdominal_decompression";
export type DecompressionMethod = "ng_rectal" | "paracentesis" | "surgical";

export type Command =
  | { type: "administer_bolus"; fluid: "crystalloid" | "prbc" | "albumin"; ml: number }
  | { type: "set_infusion"; drug: Drug; rate: number }
  | { type: "set_ecmo"; rpm?: number; sweep_lpm?: number; fio2?: number; clamped?: boolean; venous_return_fraction?: number }
  | { type: "draw_abg"; site: AbgSite }
  | { type: "order_lab_panel"; panel: LabPanel; stat?: boolean }
  | { type: "transfuse_blood_product"; product: BloodProduct; units: number }
  | { type: "insert_impella"; model: "CP" | "5.5" | "RP"; p_level: number }
  | { type: "set_impella"; device?: ImpellaDevice; p_level?: number; position?: ImpellaPosition }
  | { type: "set_impella_purge"; device?: ImpellaDevice; action?: "flush" | "replace_cassette"; dextrose_percent?: 5 | 10 | 20 }
  | ({ type: "set_temporary_vad"; vad: "rvad" | "lvad" } & TemporaryVadChanges)
  | { type: "insert_temporary_vad"; config: "RVAD" | "LVAD"; speed_rpm: number; inflow_site?: "ra" | "la" | "lv"; cannula?: "surgical" | "LA_FA_Transseptal"; arterial_fr?: 15 | 17 }
  | { type: "relieve_tamponade"; method: "surgical_reexploration" | "pericardiocentesis" }
  | { type: "insert_lv_vent"; site: VentSite; size_fr?: number; open_pct?: number }
  | { type: "set_lv_vent"; open_pct?: number; action?: "flush" | "revise" }
  | { type: "set_iabp" } & IabpChanges
  | { type: "insert_iabp"; balloon_volume_ml: 30 | 40 | 50; ratio: 1 | 2 | 3 }
  | { type: "chest_tube"; site: "mediastinal" | "pericardial" | "left_pleural" | "right_pleural"; action?: "insert" | "remove"; route?: "subxiphoid" | "lateral" }
  | { type: "set_heartmate3" } & Hm3Changes
  | ({ type: "start_crrt"; access: "catheter" | "ecmo" } & CrrtSettings)
  | ({ type: "set_crrt" } & CrrtSettings)
  | { type: "crrt_action"; action: CrrtAction }
  | { type: "order_cxr" }
  | { type: "order_ecg" }
  | { type: "set_monitor_lead"; lead: string }
  | { type: "administer_diuretic"; drug: "furosemide" | "bumetanide"; dose_mg: number }
  | { type: "administer_drug_dose"; drug: DoseDrug; dose?: number }
  | { type: "connect_pacemaker"; lead_type: "epicardial" | "transvenous"; mode?: PacingMode; rate?: number; atrial_wires?: boolean }
  | ({ type: "set_pacemaker" } & PacemakerChanges)
  | { type: "pacemaker_action"; action: PacemakerActionName; chamber?: "A" | "V" }
  | { type: "remove_device"; device: RemovableDevice }
  | { type: "initiate_ecmo"; mode: "VA" | "VV"; rpm: number; return_site?: "femoral" | "axillary" | "central"; sweep_lpm?: number; fio2?: number; distal_perfusion?: boolean }
  // Instructor / scenario-control commands (role-gated in Step 3)
  | { type: "give_volume"; ml: number }
  | { type: "set_patient"; lv_contractility?: number; rv_contractility?: number; pericardial_pressure?: number; ventilator_fio2?: number; peep?: number }
  | { type: "inject_fault"; fault: string; severity?: number }
  | ({ type: "set_ventilator" } & VentChanges)
  | { type: "adjust_cannula"; cannula: "venous" | "return" | "dpc"; action: "advance_2cm" | "pullback_2cm" | "flush_dpc" }
  | { type: "ecmo_circuit_action"; action: EcmoCircuitActionName }
  | ({ type: "change_cannula" } & ChangeCannulaArgs)
  | { type: "bedside_care"; action: BedsideCareAction; method?: DecompressionMethod }
  | { type: "set_impella_purge"; purge_resistance?: number; purge_leak?: boolean };

export interface IabpChanges {
  pumping?: boolean;
  ratio?: 1 | 2 | 3;
  inflate_offset_ms?: number;
  deflate_offset_ms?: number;
  trigger?: "ecg" | "pressure";
  augmentation_pct?: number;
  /** Reposition the catheter (a procedural act, not a console setting). */
  position?: "correct" | "proximal" | "distal";
  /** Exchange the balloon for one of this displacement volume. */
  balloon_volume_ml?: 30 | 40 | 50;
}

export interface Hm3Changes {
  speed_rpm?: number;
  low_speed_limit_rpm?: number;
  artificial_pulse?: boolean;
  low_flow_alarm_lpm?: number;
  speed_ramp?: "start" | "abort";
  reconnect_driveline?: boolean;
  power_source?: "mains" | "batteries";
}

export type ImpellaPosition = "correct" | "inlet_against_wall" | "too_deep" | "in_aorta" | "outlet_in_rv";

export const DRUG_LIMITS: Record<Drug, { max: number; step: number; label: string; unit: string }> = {
  norepinephrine: { max: 1, step: 0.01, label: "Norepinephrine", unit: "mcg/kg/min" },
  epinephrine: { max: 0.5, step: 0.01, label: "Epinephrine", unit: "mcg/kg/min" },
  vasopressin: { max: 0.1, step: 0.01, label: "Vasopressin", unit: "units/min" },
  dobutamine: { max: 20, step: 0.5, label: "Dobutamine", unit: "mcg/kg/min" },
  dopamine: { max: 20, step: 0.5, label: "Dopamine", unit: "mcg/kg/min" },
  milrinone: { max: 0.75, step: 0.125, label: "Milrinone", unit: "mcg/kg/min" },
  esmolol: { max: 300, step: 25, label: "Esmolol", unit: "mcg/kg/min" },
  nicardipine: { max: 15, step: 0.5, label: "Nicardipine", unit: "mg/hr" },
  inhaled_nitric_oxide: { max: 40, step: 5, label: "Inhaled nitric oxide", unit: "ppm" },
  heparin: { max: 40, step: 1, label: "Heparin", unit: "units/kg/hr" },
  bivalirudin: { max: 0.5, step: 0.01, label: "Bivalirudin", unit: "mg/kg/hr" },
  furosemide: { max: 40, step: 1, label: "Furosemide", unit: "mg/hr" },
  methylene_blue: { max: 1, step: 0.1, label: "Methylene blue", unit: "mg/kg/hr" },
};

/** Doses the bedside can give in one step, with the usual dose and how long it runs in. */
export const DOSE_DRUGS: { drug: DoseDrug; label: string; dose: number; unit: string; over: string }[] = [
  { drug: "methylene_blue", label: "Methylene blue", dose: 1.5, unit: "mg/kg", over: "over ~30 min" },
  { drug: "hydroxocobalamin", label: "Hydroxocobalamin", dose: 5, unit: "g", over: "over ~15 min" },
];

export const DRUGS = Object.keys(DRUG_LIMITS) as Drug[];

export function backendWsUrl(roomId: string, scenario?: string): string {
  const base =
    process.env.NEXT_PUBLIC_BACKEND_WS_URL ??
    (typeof window !== "undefined"
      ? `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.hostname}:8000`
      : "ws://localhost:8000");
  const q = scenario ? `?scenario=${encodeURIComponent(scenario)}` : "";
  return `${base}/ws/room/${encodeURIComponent(roomId)}${q}`;
}
