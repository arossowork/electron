read_liberty /foss/pdks/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__tt_025C_5v00.lib.gz
read_verilog /work/runs/icflow/final/nl/counter8.nl.v
link_design counter8
read_sdc /work/runs/icflow/final/sdc/counter8.sdc
read_spef /work/runs/icflow/final/spef/nom/counter8.nom.spef
proc ic_find {name} {
  set o [get_ports -quiet $name]
  if {[llength $o] == 0} { set o [get_pins -quiet $name] }
  return $o
}
set todo {}
foreach spec [list [list max 3 setup] [list min 1 hold]] {
  lassign $spec dir count kind
  if {$count < 1} continue
  foreach pe [find_timing_paths -path_delay $dir -group_path_count $count -unique_paths_to_endpoint] {
    lappend todo [list $dir $kind [get_full_name [$pe pin]]]
  }
}
set n 0
foreach item $todo {
  lassign $item dir kind name
  incr n
  set pin [ic_find $name]
  puts "ICFLOW_PATH $kind"
  report_checks -path_delay $dir -to $pin -format full_clock_expanded -digits 4
  write_path_spice -path_args [list -path_delay $dir -to $pin] -spice_file /work/spice/p$n.sp \
    -lib_subckt_files /work/spice/cells.sta.sp -model_file /work/spice/models.sp -power VDD -ground VSS -simulator ngspice
}
