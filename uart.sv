// Self-contained 8N1 receiver. Two synchronization stages, one midpoint sample per bit.
`timescale 1ns/1ps
module uart_rx #(parameter integer CLKS_PER_BIT = 434) (
  input wire clk, rst_n, rx,
  output reg [7:0] data_out,
  output reg data_valid, framing_error
);
  localparam [2:0] IDLE=0, START=1, DATA=2, STOP=3, WAIT_HIGH=4;
  reg [2:0] state;
  reg meta, sync_rx;
  reg [$clog2(CLKS_PER_BIT)-1:0] countdown;
  reg [7:0] shift;
  reg [2:0] bit_index;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      meta<=1; sync_rx<=1;
    end else begin
      meta<=rx; sync_rx<=meta;
    end
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      data_out<=0; data_valid<=0; framing_error<=0;
      countdown<=0; bit_index<=0; shift<=0; state<=IDLE;
    end else begin
      data_valid<=0; framing_error<=0;
      case (state)
        IDLE: if (!sync_rx) begin
          countdown<=CLKS_PER_BIT/2-1;
          state<=START;
        end
        START: if (countdown!=0) countdown<=countdown-1;
               else if (sync_rx) state<=IDLE;
               else begin
                 countdown<=CLKS_PER_BIT-1;
                 bit_index<=0; state<=DATA;
               end
        DATA: if (countdown!=0) countdown<=countdown-1;
              else begin
                shift[bit_index]<=sync_rx;
                countdown<=CLKS_PER_BIT-1;
                if (bit_index==7) state<=STOP;
                else bit_index<=bit_index+1;
              end
        STOP: if (countdown!=0) countdown<=countdown-1;
              else if (sync_rx) begin
                data_out<=shift; data_valid<=1; state<=IDLE;
              end else begin
                framing_error<=1; state<=WAIT_HIGH;
              end
        WAIT_HIGH: if (sync_rx) state<=IDLE;
        default: state<=IDLE;
      endcase
    end
  end
endmodule

`ifndef SYNTHESIS
module tb;
  reg clk=0, rst_n=1, rx=1;
  wire [7:0] data_out;
  wire data_valid, framing_error;
  localparam realtime BIT_NS = 1.0e9 / 115200.0;
  uart_rx dut(.*);
  always #10 clk=~clk;

  integer valid_count=0, error_count=0, transactions=0;
  integer expect_event=0;
  reg [7:0] expect_byte=0, last_data=0;
  reg prev_valid=0, prev_error=0;
  realtime earliest, latest;
  // Scoreboard on falling edges, after the DUT's nonblocking assignments.
  always @(negedge clk) begin
    if (!rst_n) begin
      if ({data_valid,framing_error,data_out} !== 10'b0)
        $fatal(1,"Outputs not clear during reset");
      last_data=0; prev_valid=0; prev_error=0;
    end else begin
      if (^{data_valid,framing_error,data_out} === 1'bx)
        $fatal(1,"Unknown control or payload");
      if (data_valid && framing_error) $fatal(1,"Conflicting flags");
      if ((data_valid && prev_valid) || (framing_error && prev_error))
        $fatal(1,"Flag wider than one cycle");
      if (!data_valid && data_out!==last_data) $fatal(1,"Output changed without valid");
      if (data_valid || framing_error) begin
        if (expect_event==0) $fatal(1,"Unexpected flag at %0t",$time);
        if ($realtime < earliest || $realtime > latest)
          $fatal(1,"Flag outside receiver midpoint window at %0t",$time);
        if (data_valid) begin
          if (expect_event!=1 || data_out!==expect_byte)
            $fatal(1,"Expected %02x, received %02x (event %0d)",expect_byte,data_out,expect_event);
          valid_count=valid_count+1;
        end else begin
          if (expect_event!=2) $fatal(1,"Unexpected framing fault");
          error_count=error_count+1;
        end
        expect_event=0;
      end
      prev_valid=data_valid; prev_error=framing_error; last_data=data_out;
    end
  end

  task automatic frame(input [7:0] word, input bit bad_stop, input realtime period);
    integer k;
    begin
      if (expect_event!=0) $fatal(1,"Previous frame never completed");
      transactions=transactions+1;
      expect_event=bad_stop ? 2 : 1;
      expect_byte=(transactions==1 && $test$plusargs("negative_test")) ? ~word : word;
      // Bounds refer to the nominal receiver, independent of the transmitter.
      earliest=$realtime+9.5*BIT_NS-40.0;
      latest=$realtime+9.5*BIT_NS+110.0;
      rx=0; #(period);
      for (k=0;k<8;k=k+1) begin rx=word[k]; #(period); end
      rx=!bad_stop; #(period);
      if (expect_event!=0) $fatal(1,"Missing flag in transaction %0d",transactions);
    end
  endtask

  task automatic align_phase(input integer phase);
    begin @(posedge clk); #(phase); end
  endtask

  integer k;
  initial begin
    #1 rst_n=0; #82 rst_n=1; #(BIT_NS);
    align_phase(1); frame(8'h00,0,BIT_NS);
    align_phase(7); frame(8'h55,0,BIT_NS);
    align_phase(13); frame(8'haa,0,BIT_NS);
    align_phase(19); frame(8'hff,0,BIT_NS);
    $display("PASS corner bytes at 1, 7, 13, 19 ns offsets");

    // No extra idle bits, all byte patterns, and two baud offsets.
    for (k=0;k<256;k=k+1) frame(k[7:0],0,BIT_NS);
    for (k=0;k<256;k=k+1) frame(k[7:0],0,BIT_NS/1.02);
    for (k=0;k<256;k=k+1) frame(k[7:0],0,BIT_NS/0.98);
    $display("PASS 768 consecutive frames, baud factors 1, 1.02, 0.98");

    frame(8'h96,1,BIT_NS);
    #(12*BIT_NS);  // sustained low must not trigger another report
    rx=1; #(BIT_NS); frame(8'h69,0,BIT_NS);
    $display("PASS stop-bit error, held-low line and recovery");

    align_phase(3); rx=0; #(BIT_NS); rx=1; #(2.2*BIT_NS);
    rst_n=0; #1;
    if ({data_valid,framing_error,data_out}!==10'b0) $fatal(1,"Asynchronous reset");
    #85 rst_n=1; #(11*BIT_NS);
    frame(8'h3c,0,BIT_NS);
    $display("PASS reset mid-frame, no stale byte, next frame valid");

    align_phase(4); rx=0; #5 rx=1; #(11*BIT_NS);
    align_phase(9); rx=0; #(0.36*BIT_NS); rx=1; #(11*BIT_NS);
    frame(8'h7e,0,BIT_NS); #(2*BIT_NS);
    $display("PASS idle glitches below half a bit and recovery");
    if (expect_event!=0 || transactions!=776 || valid_count!=775 || error_count!=1)
      $fatal(1,"Bad scoreboard totals");
    $display("PASS valid=%0d framing_errors=%0d transactions=%0d",valid_count,error_count,transactions);
    $finish;
  end
  initial #100000000 $fatal(1,"Simulation timeout");
endmodule
`endif
