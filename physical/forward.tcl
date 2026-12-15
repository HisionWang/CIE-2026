# Isolate the vector-data and select-to-vector paths from the integer PC mux
# that can dominate a BypassNetwork-wide report. Top-level IO budgets apply.
source $::env(VDOT_TCL)/sta.tcl
set destinations [get_ports {io_toExus_vf_*_bits_src_*}]
foreach {label from} {
    forward {io_fromExus_vf_*_bits_data*}
    select {io_fromDataPath_vf_*_bits_exuSources*}
} {
    puts "VECTOR_PATH $label"
    report_checks -from [get_ports $from] -to $destinations -path_delay max -fields {nets slew cap fanout} -digits 6
}
puts "VECTOR_PATH_END"
