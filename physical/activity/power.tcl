read_liberty $::env(LIBERTY)
read_verilog $::env(NETLIST)
link_design $::env(TOP)
source $::env(VDOT_TCL)/constraints.tcl
read_spef $::env(ROUTED_SPEF)
set_propagated_clock [get_clocks core]
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
read_vcd -scope TOP/$::env(TOP) activity.vcd
report_power -digits 8
puts "VDOT_POWER_END"
