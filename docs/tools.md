# Herramientas de FL Studio MCP

Se encontraron **111 declaraciones** en [mcp_server.py](../mcp_server.py).
Este índice estático documenta los parámetros de las funciones de nivel superior
decoradas con `@mcp.tool()`. La disponibilidad depende del entorno y del cliente MCP.
Cada nombre enlaza con la definición y sus valores por defecto.

Para regenerar el índice, ejecuta `python3 scripts/tool_catalog.py` desde la raíz.

| Herramienta | Parámetros obligatorios | Parámetros opcionales |
| --- | --- | --- |
| [`fl_align_multitrack_stems_phase`](../mcp_server.py#L2201) | — | `reference_wav`, `secondary_wav`, `max_search_ms`, `allow_polarity_invert`, `max_duration_sec`, `output_wav` |
| [`fl_analyze_audio_spectrum`](../mcp_server.py#L790) | `file_path` | — |
| [`fl_apply_exergic_mixer_matrix`](../mcp_server.py#L465) | — | — |
| [`fl_apply_psychoacoustic_noise_shaping_dither`](../mcp_server.py#L2098) | — | `input_wav`, `target_bit_depth`, `noise_shaping`, `stochastic_resonance_boost`, `max_duration_sec`, `output_wav` |
| [`fl_audit_shm_telemetry`](../mcp_server.py#L1160) | — | — |
| [`fl_balag_omega_produce`](../mcp_server.py#L2909) | — | `title`, `bpm`, `key`, `bars`, `scale_scl`, `studio_preset`, `use_analog_stems`, `use_kish_neural_timbre`, `use_balag_dsp`, `compile_flp`, `compile_midi` |
| [`fl_calculate_microtonal_retuning`](../mcp_server.py#L1257) | — | `temperament` |
| [`fl_calculate_sensory_dissonance`](../mcp_server.py#L666) | `f1`, `f2` | — |
| [`fl_calibrate_spectral_match_eq`](../mcp_server.py#L1700) | — | `input_wav`, `reference_wav`, `output_wav`, `target_curve`, `max_boost_cut_db` |
| [`fl_carve_psychoacoustic_masking`](../mcp_server.py#L1296) | — | `stem_a_path`, `stem_b_path`, `name_a`, `name_b` |
| [`fl_catalog_music_bounces`](../mcp_server.py#L868) | — | `follow_symlinks` |
| [`fl_channel_rack_control`](../mcp_server.py#L381) | `channel_index` | `action` |
| [`fl_club_balance`](../mcp_server.py#L3305) | `pistas`, `perfil`, `destino` | `mantener` |
| [`fl_club_control`](../mcp_server.py#L3244) | `mezcla`, `master`, `aportes`, `perfil` | `corte_hz` |
| [`fl_club_estado`](../mcp_server.py#L3165) | — | — |
| [`fl_club_ito`](../mcp_server.py#L3377) | `mezcla`, `referencia`, `destino` | `pasos`, `ejecutar`, `cuda`, `sin_red` |
| [`fl_club_master`](../mcp_server.py#L3322) | `mezcla`, `destino` | `lufs`, `corte_hz` |
| [`fl_club_midi`](../mcp_server.py#L3287) | `archivo`, `destino` | `bpm`, `semitonos` |
| [`fl_club_neural_swarm`](../mcp_server.py#L3407) | `destino`, `mezcla`, `referencia` | `bpm`, `semilla`, `compases`, `pasos_phrase`, `pasos_ito`, `cuda`, `sin_red` |
| [`fl_club_nueve`](../mcp_server.py#L3438) | `destino` | `semilla`, `pasos`, `lufs`, `midi` |
| [`fl_club_phrase`](../mcp_server.py#L3340) | `destino` | `bpm`, `semilla`, `compases`, `pasos`, `cuda`, `sin_red` |
| [`fl_club_producir`](../mcp_server.py#L3217) | `pistas`, `perfil`, `destino` | `mantener`, `lufs`, `corte_hz` |
| [`fl_club_rae`](../mcp_server.py#L3262) | — | — |
| [`fl_club_swarm`](../mcp_server.py#L3177) | `pistas`, `perfil`, `destino`, `bombo`, `bajo` | `referencia`, `mantener`, `lufs`, `corte_hz` |
| [`fl_club_verificar_midi`](../mcp_server.py#L3171) | — | `enviar_prueba` |
| [`fl_commit_causal_mix_transaction`](../mcp_server.py#L1138) | `mutations` | `execute_midi` |
| [`fl_compile_flp_project`](../mcp_server.py#L1279) | — | `output_path` |
| [`fl_compile_multitrack_stems_flp`](../mcp_server.py#L1915) | — | `stems_dir`, `project_title`, `bpm`, `output_flp` |
| [`fl_compile_playlist_arrangement`](../mcp_server.py#L1466) | — | `bpm`, `output_path` |
| [`fl_compose_algorithmic_modal_counterpoint`](../mcp_server.py#L2067) | — | `cantus_firmus_mode`, `bars`, `counterpoint_position`, `output_fsc`, `output_midi` |
| [`fl_convolve_acoustic_space`](../mcp_server.py#L1546) | — | `input_wav`, `output_wav`, `room_profile`, `wet_mix` |
| [`fl_decompile_binary_preset`](../mcp_server.py#L807) | `file_path` | — |
| [`fl_deconvolve_homomorphic_cepstrum`](../mcp_server.py#L2169) | — | `input_wav`, `resonance_source_wav`, `quefrency_cutoff_ms`, `formant_emphasis_db`, `max_duration_sec`, `output_wav` |
| [`fl_decorrelate_spatial_ambisonics`](../mcp_server.py#L1643) | — | `input_wav`, `output_wav`, `diffuse_amount`, `cascaded_stages` |
| [`fl_demix_multitrack_nmf_blind`](../mcp_server.py#L1759) | — | `input_wav`, `output_dir`, `num_components`, `nmf_iterations` |
| [`fl_denoise_wavelet_packet_transform`](../mcp_server.py#L2333) | — | `input_wav`, `threshold_multiplier`, `levels`, `soft_threshold`, `max_duration_sec`, `output_wav` |
| [`fl_deploy_custom_piano_roll_script`](../mcp_server.py#L699) | `script_name`, `code_content` | `overwrite` |
| [`fl_diagnose_daw_health_kernel`](../mcp_server.py#L1176) | — | — |
| [`fl_encode_ambisonics_bformat`](../mcp_server.py#L1359) | — | `input_wav`, `output_wav`, `azimuth_deg`, `elevation_deg`, `distance_m`, `rotate_yaw_deg`, `rotate_pitch_deg`, `rotate_roll_deg` |
| [`fl_encode_higher_order_ambisonics_hoa3`](../mcp_server.py#L2233) | — | `input_wav`, `azimuth_deg`, `elevation_deg`, `binaural_decode`, `max_duration_sec`, `output_wav` |
| [`fl_export_web_audio_hud`](../mcp_server.py#L546) | — | — |
| [`fl_extract_harmonic_perceptual_features`](../mcp_server.py#L2005) | — | `input_wav`, `top_candidates`, `output_json` |
| [`fl_generate_air_moon_safari_multitrack`](../mcp_server.py#L622) | — | `bpm` |
| [`fl_generate_dark_cyber_flamenco`](../mcp_server.py#L429) | — | `bars` |
| [`fl_generate_euclidean_rhythm`](../mcp_server.py#L517) | — | `pulses`, `steps`, `bars`, `bpm`, `note_number`, `swing_percent`, `track_name` |
| [`fl_generate_fsc_score`](../mcp_server.py#L1000) | — | `output_path`, `root_pitch`, `bars` |
| [`fl_generate_maceo_plex_kick`](../mcp_server.py#L588) | — | `fundamental_hz`, `bpm`, `length_bars` |
| [`fl_generate_midi_cc_automation`](../mcp_server.py#L1062) | — | `curve_type`, `bars`, `bpm` |
| [`fl_generate_satin_jackets_penrose`](../mcp_server.py#L605) | — | `bpm` |
| [`fl_generate_scala_tunings`](../mcp_server.py#L642) | — | `temperament` |
| [`fl_generate_sytrus_microtonal_preset`](../mcp_server.py#L1086) | — | — |
| [`fl_get_live_telemetry`](../mcp_server.py#L935) | — | — |
| [`fl_health_check`](../mcp_server.py#L100) | — | — |
| [`fl_humanize_groove_causal`](../mcp_server.py#L1670) | — | `input_fsc`, `output_fsc`, `style`, `groove_depth`, `drift_amount`, `random_seed` |
| [`fl_inspect_binary_header`](../mcp_server.py#L735) | `file_path` | — |
| [`fl_list_piano_roll_scripts`](../mcp_server.py#L687) | — | — |
| [`fl_marker_navigation`](../mcp_server.py#L407) | `action` | — |
| [`fl_master_audio_ebu_r128`](../mcp_server.py#L1580) | — | `input_wav`, `output_wav`, `target_lufs`, `target_true_peak_dbtp`, `bass_mono_crossover_hz` |
| [`fl_morph_spectral_cross_synthesis`](../mcp_server.py#L1613) | — | `carrier_wav`, `modulator_wav`, `output_wav`, `morph_factor`, `formant_preservation` |
| [`fl_mute_track`](../mcp_server.py#L249) | `track_id`, `mute` | — |
| [`fl_open_project_or_midi`](../mcp_server.py#L565) | `file_path` | `auto_confirm` |
| [`fl_optimize_tonnetz_voice_leading`](../mcp_server.py#L1786) | — | `base_progression`, `target_mode`, `transformation_cycle`, `bars`, `output_fsc` |
| [`fl_query_daw_window_state`](../mcp_server.py#L907) | — | — |
| [`fl_rae_audit_all_plugins`](../mcp_server.py#L2985) | — | `write_artifacts`, `plugins_root`, `simulation`, `real_io_evidence_dir` |
| [`fl_rae_automate_flex_and_plugins_human`](../mcp_server.py#L3044) | — | `preset_style`, `bpm`, `bars`, `send_live_midi` |
| [`fl_rae_produce_andras_lindstrom_balearic_opener`](../mcp_server.py#L3140) | — | `track_title`, `bpm`, `key_root_hz` |
| [`fl_rae_produce_deep_studio_laws_8_to_14`](../mcp_server.py#L3116) | — | `bpm`, `key_root_hz`, `bars` |
| [`fl_rae_produce_human_masterpiece`](../mcp_server.py#L3092) | — | `bpm`, `key_root_hz`, `bars` |
| [`fl_rae_render_complex_arrangement_and_buildup`](../mcp_server.py#L3069) | — | `bpm`, `key_root_hz`, `buildup_bars`, `drop_bars` |
| [`fl_rae_reverse_engineer_plugin`](../mcp_server.py#L2963) | `plugin_name` | — |
| [`fl_rae_sculpt_human_kick_and_sidechain`](../mcp_server.py#L3017) | — | `bpm`, `key_root_hz`, `bars`, `kick_style`, `sidechain_depth_sub`, `sidechain_depth_high` |
| [`fl_rae_search_lexicon`](../mcp_server.py#L2975) | — | `query` |
| [`fl_rearrange_slices_generative`](../mcp_server.py#L1222) | — | `style`, `bars`, `bpm`, `random_seed` |
| [`fl_render_headless_audio_preview`](../mcp_server.py#L446) | — | — |
| [`fl_render_multitrack_stems_pack`](../mcp_server.py#L500) | — | — |
| [`fl_render_tui_cockpit`](../mcp_server.py#L1244) | — | — |
| [`fl_run_self_test`](../mcp_server.py#L2371) | — | — |
| [`fl_saturate_audio_wdf_analog`](../mcp_server.py#L1814) | — | `input_wav`, `output_wav`, `drive_db`, `tube_bias`, `tone_bass`, `tone_mid`, `tone_treble`, `mix_wet` |
| [`fl_saturate_volterra_kernel_analog`](../mcp_server.py#L2297) | — | `input_wav`, `drive_db`, `transformer_iron`, `triode_warmth`, `tape_saturation`, `mix_wet`, `max_duration_sec`, `output_wav` |
| [`fl_select_mixer_track`](../mcp_server.py#L318) | `track_id` | — |
| [`fl_send_raw_midi`](../mcp_server.py#L828) | `channel`, `message_type`, `data1` | `data2` |
| [`fl_separate_harmonic_percussive`](../mcp_server.py#L1433) | — | `input_wav`, `output_dir`, `time_kernel_frames`, `freq_kernel_bins`, `mask_power` |
| [`fl_set_mixer_pan`](../mcp_server.py#L231) | `track_id`, `pan` | — |
| [`fl_set_mixer_stereo_separation`](../mcp_server.py#L281) | `track_id`, `separation` | — |
| [`fl_set_mixer_volume`](../mcp_server.py#L213) | `track_id`, `volume` | — |
| [`fl_set_tempo`](../mcp_server.py#L193) | `bpm` | — |
| [`fl_setup_sidechain`](../mcp_server.py#L298) | `source_track`, `target_track` | — |
| [`fl_shape_multiband_transients`](../mcp_server.py#L1880) | — | `input_wav`, `output_wav`, `low_transient_db`, `low_sustain_db`, `mid_transient_db`, `mid_sustain_db`, `high_transient_db`, `high_sustain_db` |
| [`fl_simulate_binaural_room_acoustics`](../mcp_server.py#L1941) | — | `input_wav`, `room_dims`, `source_pos`, `listener_pos`, `reflection_order`, `wall_reflectivity`, `wet_mix`, `output_wav` |
| [`fl_slice_audio_transients`](../mcp_server.py#L1028) | — | `input_wav`, `output_dir`, `sensitivity`, `min_slice_ms`, `bpm` |
| [`fl_solo_track`](../mcp_server.py#L265) | `track_id`, `solo` | — |
| [`fl_spatialize_binaural_3d`](../mcp_server.py#L1399) | — | `input_wav`, `output_wav`, `azimuth_deg`, `elevation_deg`, `distance_m` |
| [`fl_start_cockpit_server`](../mcp_server.py#L1103) | — | `port` |
| [`fl_stop_cockpit_server`](../mcp_server.py#L1120) | — | — |
| [`fl_swarm1000_automix_plan`](../mcp_server.py#L2845) | — | `tracks_dir` |
| [`fl_swarm1000_dispatch_midi_state`](../mcp_server.py#L2869) | — | `crossfader`, `bass_split`, `deck_a_filter`, `deck_b_filter`, `ms_evaporation`, `satori_reverb` |
| [`fl_swarm1000_launch_cockpit`](../mcp_server.py#L2810) | — | `snapshot_only` |
| [`fl_synthesize_chaotic_attractor_oscillator`](../mcp_server.py#L2265) | — | `attractor_type`, `base_frequency_hz`, `chaos_parameter`, `duration_sec`, `stereo_spread`, `output_wav` |
| [`fl_synthesize_formant_vocal_tract`](../mcp_server.py#L2032) | — | `vowel`, `duration_sec`, `pitch_midi`, `vibrato_rate_hz`, `vibrato_depth_semitones`, `aspiration_noise_ratio`, `output_wav` |
| [`fl_synthesize_granular_cloud`](../mcp_server.py#L1509) | — | `input_wav`, `output_wav`, `grain_duration_ms`, `density_grains_per_sec`, `time_stretch_ratio`, `pitch_scatter_cents`, `output_duration_sec` |
| [`fl_synthesize_modal_plate_resonator`](../mcp_server.py#L2131) | — | `material`, `length_m`, `width_m`, `thickness_mm`, `strike_pos`, `strike_force`, `duration_sec`, `max_modes`, `output_wav` |
| [`fl_synthesize_neuroacoustic_entrainment`](../mcp_server.py#L1329) | — | `wave_type`, `duration_sec`, `carrier_freq_hz` |
| [`fl_synthesize_shepard_risset_glissando`](../mcp_server.py#L1976) | — | `duration_sec`, `glissando_rate_oct_per_sec`, `direction`, `barberpole_spin_hz`, `output_wav` |
| [`fl_synthesize_spectral_freeze_drone`](../mcp_server.py#L1849) | — | `input_wav`, `freeze_time_sec`, `output_duration_sec`, `output_wav`, `shimmer_depth`, `phase_diffusion` |
| [`fl_synthesize_waveguide_flute`](../mcp_server.py#L1729) | — | `pitch_midi`, `duration_sec`, `breath_pressure`, `vibrato_rate_hz`, `vibrato_depth_cents`, `output_wav` |
| [`fl_toggle_window`](../mcp_server.py#L334) | `window_name` | — |
| [`fl_transcribe_audio_to_score`](../mcp_server.py#L1196) | — | `wav_path`, `hop_ms`, `bpm` |
| [`fl_transport_control`](../mcp_server.py#L161) | `action` | — |
| [`fl_trigger_export_shortcut`](../mcp_server.py#L974) | — | `format` |
| [`fl_verify_installed_io`](../mcp_server.py#L2999) | `evidence_dir` | `include_plugins`, `include_applications` |
| [`fl_verify_mixer_gain_staging`](../mcp_server.py#L1488) | — | `faders`, `sends`, `target_headroom_db` |
