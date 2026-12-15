# Buffer nets where a placement-based length bound missed a routing detour.
# The pin stays on a short local net. The buffer drives the original route.
proc buffer_violations {pass} {
  set block [ord::get_db_block]
  set stage [format "limits_%02d.rpt" $pass]
  report_check_types -max_capacitance -max_slew -violators -digits 6 > $stage
  set fd [open $stage]
  set unique [dict create]
  while {[gets $fd line] >= 0} {
    if {[regexp {^(\S+)/(\w+)\s+[\d.]+\s+[\d.]+\s+[-\d.]+\s+\(VIOLATED\)} $line all cell pin]} {
      dict set unique [list $cell $pin] 1
    }
  }
  close $fd
  puts "VDOT_LOADS $pass [dict size $unique]"
  if {[dict size $unique] == 0} { return 0 }
  set lib [[ord::get_db] findMaster BUF_X8]
  global_route -start_incremental
  set i 0
  foreach key [dict keys $unique] {
    lassign $key name pin
    set inst [$block findInst $name]
    set port [$inst findITerm $pin]
    set net [$port getNet]
    if {[$port getIoType] ne "OUTPUT" || [$net getSigType] ne "SIGNAL"} {
      error "unexpected net on $name/$pin"
    }
    set tag "dot_repair_${pass}_$i"
    set local [odb::dbNet_create $block "${tag}_net"]
    set buf [odb::dbInst_create $block $lib $tag]
    $buf setOrient [$inst getOrient]
    lassign [$inst getLocation] x y
    $buf setLocation $x $y
    $buf setPlacementStatus PLACED
    $port disconnect
    $port connect $local
    [$buf findITerm A] connect $local
    [$buf findITerm Z] connect $net
    incr i
  }
  global_connect
  detailed_placement
  check_placement
  global_route -end_incremental -congestion_iterations 35 -guide_file route.guide -verbose
  estimate_parasitics -global_routing
  return $i
}
