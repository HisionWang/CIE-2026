set here $::env(VDOT_TCL)
foreach lib [split $::env(LIBERTY) ":"] { read_liberty $lib }
read_verilog $::env(NETLIST)
link_design $::env(TOP)
source $here/constraints.tcl
if {[info exists ::env(ROUTED_SPEF)]} {
  read_spef $::env(ROUTED_SPEF)
  set_propagated_clock [get_clocks core]
  source $here/annotation.tcl
}
source $here/report.tcl
