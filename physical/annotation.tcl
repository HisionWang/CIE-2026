# Do not accept a positive WNS when any live fanout lacks extracted RC.
# OpenSTA also lists unused complementary Q outputs and CTS load cells.
report_parasitic_annotation -report_unannotated > unannotated.log
set fp [open unannotated.log r]
set lines [split [read $fp] "\n"]
close $fp
set count 0
foreach line $lines {
  if {[regexp {^Found ([0-9]+) partially} $line]} {puts $line; break}
  if {[regexp {^Found ([0-9]+) unannotated} $line]} {puts $line; continue}
  set name [string trim $line]
  if {$name eq ""} {continue}
  set ports [get_ports -quiet [list $name]]
  set pins [get_pins -quiet [list $name]]
  if {[llength $ports] + [llength $pins] != 1} {error "no unique driver $name"}
  if {[llength $ports]} {
    set nets [get_nets -quiet [list $name]]
  } else {
    set nets [get_nets -quiet -of_objects $pins]
  }
  foreach net $nets {
    if {$net eq "NULL"} {continue}
    set labels [get_pins -quiet -of_objects $net]
    set ios [get_ports -quiet -of_objects $net]
    if {[llength $labels] + [llength $ios] > 1} {error "missing RC on loaded net at $name"}
  }
  incr count
}
puts "VDOT_NO_LOAD $count"
