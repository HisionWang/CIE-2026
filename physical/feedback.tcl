# Preserve hierarchy so the two waypoints refer to real instance pins.
read_liberty $::env(LIBERTY)
read_verilog return.v
link_design VFReturn
source $::env(VDOT_TCL)/constraints.tcl
puts "VDOT_CHECK_BEGIN"
check_setup -verbose
puts "VDOT_CHECK_END"
source groups.tcl
foreach source {13 15} {
  set writeback [get_pins vf$source/io_out_bits_data_0*]
  foreach target {13 15} {
    set captures [get_pins pipe$target/io_in_bits_src_*]
    puts "FEEDBACK all $source $target [llength $writeback] [llength $captures]"
    foreach type {max min} {
      report_checks -through $writeback -through $captures -path_delay $type \
        -fields {nets slew cap fanout} -digits 6
    }
    foreach group {byte products} {
      if {![info exists pins($source,$group)]} continue
      set launch [get_pins $pins($source,$group)]
      puts "FEEDBACK $group $source $target [llength $launch] [llength $captures]"
      foreach type {max min} {
        report_checks -from $launch -through $writeback -through $captures \
          -path_delay $type -fields {nets slew cap fanout} -digits 6
      }
    }
  }
}
puts "FEEDBACK_END"

proc stage_check {unit label launch target} {
  global pins
  set to [get_pins [string map {/CK /D} $pins($unit,$target)]]
  if {$launch eq "src"} {
    set from [get_pins pipe$unit/io_out_bits_src_*]
    set filter -through
  } else {
    set from [get_pins $pins($unit,$launch)]
    set filter -from
  }
  puts "STAGE $unit $label [llength $from] [llength $to]"
  foreach type {max min} {
    report_checks $filter $from -to $to -path_delay $type -fields {nets slew cap fanout} -digits 6
  }
}
stage_check 13 mac_in src mac
stage_check 13 mac_product mac products
if {[info exists pins(13,cut)]} {
    stage_check 13 booth_in src cut
    stage_check 13 booth_add cut byte
} elseif {[info exists pins(13,byte)]} {
    stage_check 13 booth_in src byte
    stage_check 15 booth_in src byte
}
puts "STAGE_END"
