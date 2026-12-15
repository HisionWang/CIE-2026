# Nangate45 block implementation, one clock, fixed utilization and pin layers.
set here $::env(VDOT_TCL)
set p $::env(PLATFORM_DIR)
read_lef $p/lef/NangateOpenCellLibrary.tech.lef
read_lef $p/lef/NangateOpenCellLibrary.macro.mod.lef
read_liberty $::env(LIBERTY)
read_verilog $::env(NETLIST)
link_design $::env(TOP)
source $here/constraints.tcl
set wrapper [expr {$::env(TOP) ne "VDotSlice"}]
set util [expr {$wrapper ? 25 : 38}]
set density [expr {$wrapper ? 0.40 : 0.55}]
initialize_floorplan -utilization $util -aspect_ratio 1 -core_space 5 \
    -site FreePDK45_38x28_10R_NP_162NW_34O
source $p/make_tracks.tcl
source $p/setRC.tcl
source $p/global_connect.tcl
global_connect
source $p/grid_strategy-M1-M4-M7.tcl
pdngen
set_routing_layers -signal metal2-metal10 -clock metal4-metal10
set_global_routing_layer_adjustment metal2-metal3 [expr {$wrapper ? 0.14 : 0.50}]
set_global_routing_layer_adjustment metal4-metal10 [expr {$wrapper ? 0.05 : 0.25}]
global_placement -skip_io -density $density
place_pins -hor_layers metal5 -ver_layers metal6
# Full execution units have large input cones, especially asynchronous reset.
# Give repair_design a real driver to size before it meets the CTS tree.
if {$wrapper} {
  buffer_ports -inputs
  set_max_fanout 32 [current_design]
  global_placement -routability_driven -density $density
} else {
  global_placement -density $density
}
estimate_parasitics -placement
repair_design
detailed_placement
clock_tree_synthesis -root_buf CLKBUF_X3 -buf_list {CLKBUF_X2 CLKBUF_X3} -sink_clustering_enable
set_propagated_clock [get_clocks core]
detailed_placement
estimate_parasitics -placement
repair_timing -setup -setup_margin 0.050
repair_timing -hold -hold_margin 0.020
detailed_placement
check_placement
estimate_parasitics -placement
puts "VDOT_PLACED"
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
write_db placed.odb
global_route -guide_file route.guide -congestion_iterations [expr {$wrapper ? 35 : 20}] -verbose
estimate_parasitics -global_routing
if {$wrapper} {
  # The larger wrappers benefit from a second pass using global-route RC.
  # Length is in micrometres. Margins are optimization targets only.
  for {set step 0} {$step < 2} {incr step} {
    global_route -start_incremental
    repair_design -slew_margin 15 -cap_margin 25 -max_wire_length 165
    if {$step == 0} {repair_timing -setup -setup_margin 0.140}
    repair_timing -hold -hold_margin 0.050
    detailed_placement
    check_placement
    global_route -end_incremental -congestion_iterations 35 -guide_file route.guide -verbose
    estimate_parasitics -global_routing
  }
  source $here/load_repair.tcl
  for {set pass 0} {$pass < 4} {incr pass} {
    if {![buffer_violations $pass]} break
  }
  global_connect
}
puts "VDOT_GLOBAL"
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
write_db global.odb
detailed_route -output_drc drc.rpt -output_maze maze.log
write_db routed.odb
write_def routed.def
write_verilog routed.v
define_process_corner -ext_model_index 0 X
extract_parasitics -ext_model_file $p/rcx_patterns.rules
write_spef routed.spef
report_design_area
puts "VDOT_ROUTED"
