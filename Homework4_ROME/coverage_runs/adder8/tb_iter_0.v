`timescale 1ns/1ps

module adder8_tb;
    reg  [7:0] a;
    reg  [7:0] b;
    reg        cin;
    wire [7:0] sum;
    wire       cout;

    integer failures;

    adder8 dut (
        .a(a),
        .b(b),
        .cin(cin),
        .sum(sum),
        .cout(cout)
    );

    task check;
        input [7:0] in_a;
        input [7:0] in_b;
        input       in_cin;
        reg   [8:0] expected;
        begin
            a   = in_a;
            b   = in_b;
            cin = in_cin;
            #1;
            expected = in_a + in_b + in_cin;
            if ({cout, sum} !== expected) begin
                $display("ERROR: a=%h b=%h cin=%b -> cout=%b sum=%h expected cout=%b sum=%h",
                         in_a, in_b, in_cin, cout, sum, expected[8], expected[7:0]);
                failures = failures + 1;
            end
        end
    endtask

    initial begin
        failures = 0;
        a = 0;
        b = 0;
        cin = 0;

        // Small directed baseline (intentionally NOT exhaustive)
        check(8'h00, 8'h00, 1'b0);
        check(8'h01, 8'h02, 1'b0);
        check(8'h0F, 8'h01, 1'b0);   // carry from low nibble into high nibble
        check(8'h12, 8'h34, 1'b0);
        check(8'h20, 8'h10, 1'b1);

        if (failures == 0)
            $display("All tests passed!");
        else
            $display("Some tests failed (%0d mismatches)", failures);

        #1;
        $finish;
    end
endmodule
