source $::env(VDOT_TCL)/sta.tcl
# Keep primary-IO budgets on the outer paths. Both MACs expose the same
# 128-bit product tap, 64-bit architectural result and 8 saturation bits.
set inputs [all_inputs -no_clock]
set outputs [all_outputs]
set starts [all_registers -clock_pins]
set ends [all_registers -data_pins]
foreach {name launch capture} [list input $inputs $ends internal $starts $ends output $starts $outputs] {
  puts "MAC_PATH $name [llength $launch] [llength $capture]"
  foreach type {max min} {
    report_checks -from $launch -to $capture -path_delay $type -fields {nets slew cap fanout} -digits 6
  }
}
puts "MAC_PATH_END"
