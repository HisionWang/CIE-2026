// Passive probes on the generated MinimalConfig. No force, delay or DUT drive.
// The dotted fields travel from the IQ to the execution unit for precise tval.
module DotExecutionLog #(parameter int Port = 13) (
    input clock, reset,
    input io_flush_valid, io_flush_bits_robIdx_flag, io_flush_bits_level,
    input [5:0] io_flush_bits_robIdx_value,
    input io_in_valid, io_in_ready, io_in_bits_dotTrap_valid,
    input [16:0] io_in_bits_dotTrap_fields,
    input [8:0] io_in_bits_fuOpType,
    input [127:0] io_in_bits_src_0, io_in_bits_src_1, io_in_bits_src_2, io_in_bits_src_4,
    input io_in_bits_robIdx_flag,
    input [5:0] io_in_bits_robIdx_value,
    input [7:0] io_in_bits_pdest,
    input io_out_valid, io_out_ready, io_out_bits_robIdx_flag,
    input [5:0] io_out_bits_robIdx_value,
    input [7:0] io_out_bits_pdest,
    input io_out_bits_exceptionVec_2,
    input [127:0] io_out_bits_data_0, io_out_bits_data_1, io_out_bits_data_2
);
    integer stream;
    integer tick = 0;
    initial begin
        stream = $fopen($sformatf("vf%0d.csv", Port), "w");
        if (stream == 0) $fatal(1, "cannot open vector event log");
    end
    always @(posedge clock) begin
        tick <= tick + 1;
        if (!reset) begin
            if (io_flush_valid) $fdisplay(stream, "%0d,F,%0d,%0d", tick,
                io_flush_bits_robIdx_flag * 48 + io_flush_bits_robIdx_value, io_flush_bits_level);
            if (io_in_valid && io_in_bits_dotTrap_valid)
                $fdisplay(stream, "%0d,I,%0d,%0d,%0d,%0h,%0h,%0d,%032h,%032h,%032h", tick,
                    io_in_bits_robIdx_flag * 48 + io_in_bits_robIdx_value, io_in_bits_pdest,
                    io_in_ready, io_in_bits_fuOpType, io_in_bits_dotTrap_fields, io_in_bits_src_4[7:0],
                    io_in_bits_src_0, io_in_bits_src_1, io_in_bits_src_2);
            if (io_out_valid) $fdisplay(stream, "%0d,W,%0d,%0d,%0d,%0d,%032h,%0d", tick,
                io_out_bits_robIdx_flag * 48 + io_out_bits_robIdx_value,
                io_out_bits_pdest, io_out_ready, io_out_bits_exceptionVec_2, io_out_bits_data_0,
                io_out_bits_data_0 == io_out_bits_data_1 && io_out_bits_data_0 == io_out_bits_data_2);
        end
    end
    final $fclose(stream);
endmodule
bind ExeUnit_13 DotExecutionLog #(.Port(13)) observe_execution (.*);
`ifdef FAST_DOT
bind ExeUnit_15 DotExecutionLog #(.Port(15)) observe_execution (.*);
`else
// In the non-fast builds VFEX2 can still supply an ordinary vector producer,
// although it cannot issue a dot and has no illegal-instruction output.
bind ExeUnit_15 DotExecutionLog #(.Port(15)) observe_execution (
    .io_in_bits_dotTrap_valid(1'b0), .io_in_bits_dotTrap_fields(17'b0),
    .io_out_bits_exceptionVec_2(1'b0), .*);
`endif

`define DOT_ENQ_PORT(N) \
    input io_enq_req_``N``_valid, io_enq_req_``N``_bits_firstUop, \
    input io_enq_req_``N``_bits_robIdx_flag, input [5:0] io_enq_req_``N``_bits_robIdx_value, \
    input [31:0] io_enq_req_``N``_bits_instr, input [49:0] io_enq_req_``N``_bits_pc, \
    input [7:0] io_enq_req_``N``_bits_pdest
`define DOT_RET_PORT(N) \
    input io_commits_commitValid_``N, input io_commits_robIdx_``N``_flag, \
    input [5:0] io_commits_robIdx_``N``_value, input [31:0] io_commits_info_``N``_debug_instr, \
    input [49:0] io_commits_info_``N``_debug_pc, input [7:0] io_commits_info_``N``_debug_pdest
module DotRobLog (
    input clock, reset, io_enq_canAccept, io_commits_isCommit,
    input io_redirect_valid, io_redirect_bits_robIdx_flag, io_redirect_bits_level,
    input [5:0] io_redirect_bits_robIdx_value,
    `DOT_ENQ_PORT(0), `DOT_ENQ_PORT(1), `DOT_ENQ_PORT(2),
    `DOT_ENQ_PORT(3), `DOT_ENQ_PORT(4), `DOT_ENQ_PORT(5),
    `DOT_RET_PORT(0), `DOT_RET_PORT(1), `DOT_RET_PORT(2), `DOT_RET_PORT(3),
    `DOT_RET_PORT(4), `DOT_RET_PORT(5), `DOT_RET_PORT(6), `DOT_RET_PORT(7)
);
    integer stream;
    integer tick = 0;
    initial begin
        stream = $fopen("rob.csv", "w");
        if (stream == 0) $fatal(1, "cannot open ROB event log");
    end
    function automatic bit custom(input [31:0] inst);
        custom = inst[6:0] == 7'h0b;
    endfunction
`define DOT_ENQ(N) \
    if (io_enq_canAccept && io_enq_req_``N``_valid && io_enq_req_``N``_bits_firstUop && \
        custom(io_enq_req_``N``_bits_instr)) \
        $fdisplay(stream, "%0d,Q,%0d,%0d,%0h,%08h", tick, \
            io_enq_req_``N``_bits_robIdx_flag * 48 + io_enq_req_``N``_bits_robIdx_value, \
            io_enq_req_``N``_bits_pdest, io_enq_req_``N``_bits_pc, io_enq_req_``N``_bits_instr);
`define DOT_RET(N) \
    if (io_commits_isCommit && io_commits_commitValid_``N && custom(io_commits_info_``N``_debug_instr)) \
        $fdisplay(stream, "%0d,C,%0d,%0d,%0h,%08h", tick, \
            io_commits_robIdx_``N``_flag * 48 + io_commits_robIdx_``N``_value, \
            io_commits_info_``N``_debug_pdest, io_commits_info_``N``_debug_pc, io_commits_info_``N``_debug_instr);
    always @(posedge clock) begin
        tick <= tick + 1;
        if (!reset) begin
            `DOT_ENQ(0) `DOT_ENQ(1) `DOT_ENQ(2) `DOT_ENQ(3) `DOT_ENQ(4) `DOT_ENQ(5)
            if (io_redirect_valid) $fdisplay(stream, "%0d,R,%0d,%0d", tick,
                io_redirect_bits_robIdx_flag * 48 + io_redirect_bits_robIdx_value, io_redirect_bits_level);
            `DOT_RET(0) `DOT_RET(1) `DOT_RET(2) `DOT_RET(3)
            `DOT_RET(4) `DOT_RET(5) `DOT_RET(6) `DOT_RET(7)
        end
    end
    final $fclose(stream);
endmodule
bind Rob DotRobLog observe_rob (.*);

// The OG0 interface may reject a candidate before the fixed-latency parent.
// Keep it separate from backpressure on the parent writeback port.
module DotIssueLog (
    input clock, reset,
    input io_fromVfIQ_0_0_valid, io_fromVfIQ_0_0_ready, io_toVfIQ_0_0_og0resp_valid,
    input io_fromVfIQ_0_0_bits_common_dotTrap_valid, io_fromVfIQ_0_0_bits_common_robIdx_flag,
    input [5:0] io_fromVfIQ_0_0_bits_common_robIdx_value,
    input [7:0] io_fromVfIQ_0_0_bits_common_pdest,
    input [16:0] io_fromVfIQ_0_0_bits_common_dotTrap_fields
`ifdef FAST_DOT
    ,input io_fromVfIQ_1_0_valid, io_fromVfIQ_1_0_ready, io_toVfIQ_1_0_og0resp_valid,
    input io_fromVfIQ_1_0_bits_common_dotTrap_valid, io_fromVfIQ_1_0_bits_common_robIdx_flag,
    input [5:0] io_fromVfIQ_1_0_bits_common_robIdx_value,
    input [7:0] io_fromVfIQ_1_0_bits_common_pdest,
    input [16:0] io_fromVfIQ_1_0_bits_common_dotTrap_fields
`endif
);
    integer tick = 0, stream;
    initial begin
        stream = $fopen("queue.csv", "w");
        if (stream == 0) $fatal(1, "cannot open issue event log");
    end
`define LOG_QUEUE(N,PORT) \
    if (io_fromVfIQ_``N``_0_valid && io_fromVfIQ_``N``_0_bits_common_dotTrap_valid) \
        $fdisplay(stream, "%0d,D,%0d,%0d,%0d,%0h,%0d,%0d", tick, \
        io_fromVfIQ_``N``_0_bits_common_robIdx_flag * 48 + io_fromVfIQ_``N``_0_bits_common_robIdx_value, \
        PORT, io_fromVfIQ_``N``_0_bits_common_pdest, io_fromVfIQ_``N``_0_bits_common_dotTrap_fields, \
        io_fromVfIQ_``N``_0_ready, io_toVfIQ_``N``_0_og0resp_valid);
    always @(posedge clock) begin
        tick <= tick + 1;
        if (!reset) begin
            `LOG_QUEUE(0,13)
`ifdef FAST_DOT
            `LOG_QUEUE(1,15)
`endif
        end
    end
    final $fclose(stream);
endmodule
`undef LOG_QUEUE
bind DataPath DotIssueLog observe_issue (.*);

// Record the three data operands, their selected ages and producer indices.
// Source(s) 1/2 are the two vector registers. Source 3 is the old vd for acc.
`define NET_PORTS(N) \
    input io_fromDataPath_vf_``N``_0_valid, io_fromDataPath_vf_``N``_0_ready, \
    input io_fromDataPath_vf_``N``_0_bits_dotTrap_valid, io_fromDataPath_vf_``N``_0_bits_robIdx_flag, \
    input [5:0] io_fromDataPath_vf_``N``_0_bits_robIdx_value, \
    input [7:0] io_fromDataPath_vf_``N``_0_bits_pdest, \
    input [3:0] io_fromDataPath_vf_``N``_0_bits_dataSources_0_value, \
    input [3:0] io_fromDataPath_vf_``N``_0_bits_dataSources_1_value, \
    input [3:0] io_fromDataPath_vf_``N``_0_bits_dataSources_2_value, \
    input [127:0] io_fromDataPath_vf_``N``_0_bits_src_0, io_fromDataPath_vf_``N``_0_bits_src_1, \
                  io_fromDataPath_vf_``N``_0_bits_src_2
`ifdef EARLY_WAKEUP
`define PRODUCERS(N) \
    ,input [1:0] io_fromDataPath_vf_``N``_0_bits_exuSources_0_value, \
                 io_fromDataPath_vf_``N``_0_bits_exuSources_1_value, \
                 io_fromDataPath_vf_``N``_0_bits_exuSources_2_value
`define SELECTOR(N,I) io_fromDataPath_vf_``N``_0_bits_exuSources_``I``_value
`else
`define PRODUCERS(N)
`define SELECTOR(N,I) 2'd0
`endif
module DotSourceLog (
    input clock, reset,
    `NET_PORTS(0) `PRODUCERS(0)
`ifdef FAST_DOT
    ,`NET_PORTS(1) `PRODUCERS(1)
`endif
);
    integer tick = 0, stream;
    initial begin
        stream = $fopen("sources.csv", "w");
        if (stream == 0) $fatal(1, "cannot open bypass event log");
    end
`define LOG_SOURCE(N,PORT) \
    if (io_fromDataPath_vf_``N``_0_valid && io_fromDataPath_vf_``N``_0_bits_dotTrap_valid) \
        $fdisplay(stream, "%0d,B,%0d,%0d,%0d,%0d,%0d,%0d,%032h,%0d,%0d,%032h,%0d,%0d,%032h", tick, \
        io_fromDataPath_vf_``N``_0_bits_robIdx_flag * 48 + io_fromDataPath_vf_``N``_0_bits_robIdx_value, \
        PORT, io_fromDataPath_vf_``N``_0_bits_pdest, io_fromDataPath_vf_``N``_0_ready, \
        io_fromDataPath_vf_``N``_0_bits_dataSources_0_value,`SELECTOR(N,0),io_fromDataPath_vf_``N``_0_bits_src_0, \
        io_fromDataPath_vf_``N``_0_bits_dataSources_1_value,`SELECTOR(N,1),io_fromDataPath_vf_``N``_0_bits_src_1, \
        io_fromDataPath_vf_``N``_0_bits_dataSources_2_value,`SELECTOR(N,2),io_fromDataPath_vf_``N``_0_bits_src_2);
    always @(posedge clock) begin
        tick <= tick + 1;
        if (!reset) begin
            `LOG_SOURCE(0,13)
`ifdef FAST_DOT
            `LOG_SOURCE(1,15)
`endif
        end
    end
    final $fclose(stream);
endmodule
bind BypassNetwork DotSourceLog observe_selection (.*);
`undef NET_PORTS
`undef PRODUCERS
`undef SELECTOR
`undef LOG_SOURCE

// Raw, cycle-indexed, pin-level waveform for the stage-one VADD and the
// five basic dot cases. A separate observer works on both vector ALUs.
module AddLog #(parameter int Port=13) (
    input clock, reset, io_in_valid, io_in_ready, io_in_bits_robIdx_flag,
    input [5:0] io_in_bits_robIdx_value, input [7:0] io_in_bits_pdest,
    input [34:0] io_in_bits_fuType, input [8:0] io_in_bits_fuOpType,
    input [1:0] io_in_bits_vpu_vsew,
    input [127:0] io_in_bits_src_0, io_in_bits_src_1, io_in_bits_src_4,
    input io_out_valid, io_out_ready, io_out_bits_robIdx_flag,
    input [5:0] io_out_bits_robIdx_value, input [7:0] io_out_bits_pdest,
    input [127:0] io_out_bits_data_0, io_out_bits_data_1, io_out_bits_data_2
);
    integer tick = 0, stream;
    initial begin
        stream = $fopen($sformatf("add%0d.csv", Port), "w");
        if (stream == 0) $fatal(1, "cannot open vadd waveform");
    end
    always @(posedge clock) begin
        tick <= tick + 1;
        if (!reset && tick < 5000) begin
            $fdisplay(stream, "%0d,%0d,%0d,%0d,%0d,%0h,%0h,%0d,%0d,%032h,%032h,%0d,%0d,%0d,%0d,%032h,%0d",
              tick, io_in_valid, io_in_ready,
              io_in_bits_robIdx_flag * 48 + io_in_bits_robIdx_value, io_in_bits_pdest,
              io_in_bits_fuType, io_in_bits_fuOpType, io_in_bits_vpu_vsew, io_in_bits_src_4[7:0],
              io_in_bits_src_0, io_in_bits_src_1, io_out_valid, io_out_ready,
              io_out_bits_robIdx_flag * 48 + io_out_bits_robIdx_value, io_out_bits_pdest,
              io_out_bits_data_0, io_out_bits_data_0 == io_out_bits_data_1 && io_out_bits_data_0 == io_out_bits_data_2);
        end
    end
    final $fclose(stream);
endmodule
bind ExeUnit_13 AddLog #(.Port(13)) observe_vadd (.*);
bind ExeUnit_15 AddLog #(.Port(15)) observe_vadd (.*);
