puts "VDOT_CHECK_BEGIN"
check_setup -verbose
puts "VDOT_CHECK_END"
report_checks -path_delay max -fields {nets slew cap fanout} -digits 6
report_checks -path_delay min -fields {nets slew cap fanout} -digits 6
puts "VDOT_TIMING_BEGIN"
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
report_tns -digits 6
puts "VDOT_TIMING_END"
report_check_types -max_slew -max_capacitance -violators -digits 6
puts "VDOT_REPORT_END"
