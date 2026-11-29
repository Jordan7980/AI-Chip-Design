`timescale 1ns/1ps

module adder4_tb;
    reg  [3:0] a;
    reg  [3:0] b;
    reg        cin;
    wire [3:0] sum;
    wire       cout;

    integer failures;

    adder4 dut (
        .a(a),
        .b(b),
        .cin(cin),
        .sum(sum),
        .cout(cout)
    );

    task check;
        input [3:0] in_a;
        input [3:0] in_b;
        input       in_cin;
        reg   [4:0] expected;
        begin
            a   = in_a;
            b   = in_b;
            cin = in_cin;
            #1;
            expected = in_a + in_b + in_cin;
            if ({cout, sum} !== expected) begin
                $display("ERROR: a=%h b=%h cin=%b -> cout=%b sum=%h expected cout=%b sum=%h",
                         in_a, in_b, in_cin, cout, sum, expected[4], expected[3:0]);
                failures = failures + 1;
            end
        end
    endtask

    initial begin
        failures = 0;
        a = 0;
        b = 0;
        cin = 0;

        // Small directed baseline
        check(4'h0, 4'h0, 1'b0);
        check(4'h3, 4'h4, 1'b0);
        check(4'h7, 4'h1, 1'b0);
        check(4'hF, 4'h1, 1'b0);
        check(4'h5, 4'hA, 1'b1);
        check(4'hF, 4'hF, 1'b1);

        if (failures == 0)
            $display("All tests passed!");
        else
            $display("Some tests failed (%0d mismatches)", failures);

        #1;
        $finish;
    end
endmodule
