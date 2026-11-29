`timescale 1ns/1ps

module full_adder_tb;
    reg  a;
    reg  b;
    reg  cin;
    wire sum;
    wire cout;

    integer failures;

    full_adder dut (
        .a(a),
        .b(b),
        .cin(cin),
        .sum(sum),
        .cout(cout)
    );

    task check;
        input in_a;
        input in_b;
        input in_cin;
        reg [1:0] expected;
        begin
            a   = in_a;
            b   = in_b;
            cin = in_cin;
            #1;
            expected = in_a + in_b + in_cin;
            if ({cout, sum} !== expected) begin
                $display("ERROR: a=%b b=%b cin=%b -> cout=%b sum=%b expected cout=%b sum=%b",
                         in_a, in_b, in_cin, cout, sum, expected[1], expected[0]);
                failures = failures + 1;
            end
        end
    endtask

    initial begin
        failures = 0;
        a = 0;
        b = 0;
        cin = 0;

        // Exhaustive: 8 combinations
        check(1'b0, 1'b0, 1'b0);
        check(1'b0, 1'b0, 1'b1);
        check(1'b0, 1'b1, 1'b0);
        check(1'b0, 1'b1, 1'b1);
        check(1'b1, 1'b0, 1'b0);
        check(1'b1, 1'b0, 1'b1);
        check(1'b1, 1'b1, 1'b0);
        check(1'b1, 1'b1, 1'b1);

        if (failures == 0)
            $display("All tests passed!");
        else
            $display("Some tests failed (%0d mismatches)", failures);

        #1;
        $finish;
    end
endmodule
