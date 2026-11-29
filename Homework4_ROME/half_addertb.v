`timescale 1ns/1ps

module half_adder_tb;
    reg  a;
    reg  b;
    wire sum;
    wire cout;

    integer failures;
    integer i;

    half_adder dut (
        .a(a),
        .b(b),
        .sum(sum),
        .cout(cout)
    );

    task check;
        input in_a;
        input in_b;
        reg [1:0] expected;
        begin
            a = in_a;
            b = in_b;
            #1;
            expected = in_a + in_b;
            if ({cout, sum} !== expected) begin
                $display("ERROR: a=%b b=%b -> cout=%b sum=%b expected cout=%b sum=%b",
                         in_a, in_b, cout, sum, expected[1], expected[0]);
                failures = failures + 1;
            end
        end
    endtask

    initial begin
        failures = 0;
        a = 0;
        b = 0;

        // Exhaustive: 4 combinations
        check(1'b0, 1'b0);
        check(1'b0, 1'b1);
        check(1'b1, 1'b0);
        check(1'b1, 1'b1);

        if (failures == 0)
            $display("All tests passed!");
        else
            $display("Some tests failed (%0d mismatches)", failures);

        #1;
        $finish;
    end
endmodule
