# All external budgets are fixed per technology, in the library's time unit.
# Changing PERIOD only changes the edge separation, never the IO overhead.
create_clock -name core -period $::env(PERIOD) [get_ports clock]
set nonclock [all_inputs -no_clock]
if {$::env(PLATFORM) eq "nangate45"} {
  # ns, fF
  set max_in 0.100
  set min_in 0.060
  set max_out 0.100
  set min_out -0.020
  set setup_uncertainty 0.050
  set hold_uncertainty 0.015
  set transition 0.040
  set load 4.0
} elseif {$::env(PLATFORM) eq "asap7"} {
  # ps, fF
  set max_in 50
  set min_in 30
  set max_out 50
  set min_out -10
  set setup_uncertainty 25
  set hold_uncertainty 7.5
  set transition 20
  set load 2.0
} else {
  error "missing timing budgets for $::env(PLATFORM)"
}
set_clock_uncertainty -setup $setup_uncertainty [get_clocks core]
set_clock_uncertainty -hold $hold_uncertainty [get_clocks core]
set_input_delay -clock core -max $max_in $nonclock
set_input_delay -clock core -min $min_in $nonclock
set_input_transition $transition $nonclock
set_output_delay -clock core -max $max_out [all_outputs]
set_output_delay -clock core -min $min_out [all_outputs]
set_load $load [all_outputs]
