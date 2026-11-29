`timescale 1ns/1ps

module cov_dump_wrapper;
    initial begin
        $dumpfile("/content/coverage_runs/adder8/iter_01_Refine_1/adder8_raw.vcd");
        $dumpvars(0, adder8_tb);
    end
endmodule
