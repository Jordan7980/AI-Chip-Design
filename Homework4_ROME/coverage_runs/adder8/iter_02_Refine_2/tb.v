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

        // Additional targeted tests to close toggle/combination coverage holes

        // Drive cin 1->0 transition, and create low-nibble behavior including sum[3] toggles
        check(8'h00, 8'h00, 1'b1);   // cin to 1
        check(8'h00, 8'h00, 1'b0);   // cin back to 0 (toggle 1->0)
        check(8'h07, 8'h01, 1'b0);   // sum[3]=1 without carry out of bit3
        check(8'h08, 8'h00, 1'b0);   // sum[3]=0 (sum[3] 1->0)

        // Exercise fa0 (bit0) internal combinations: a^b = 01, and (s1,cin) = 11 to get c2=1
        check(8'h00, 8'h01, 1'b0);   // bit0: a=0 b=1 (ha0 XOR sees 01)
        check(8'h00, 8'h01, 1'b1);   // bit0: s1=1 cin=1 (ha1 XOR sees 11, AND sees 11, c2=1, cout toggles)

        // Force carry chain through low adder to hit OR with c1=1 (1-) cases in fa1/fa2/fa3
        check(8'h0F, 8'h0F, 1'b0);   // low nibble generates carries at multiple stages, c4=1

        // Explicitly toggle low-nibble b[3] and ensure fa3 sees b=0 then b=1, also affect sum[3]
        check(8'h08, 8'h00, 1'b0);   // b3=0
        check(8'h08, 8'h08, 1'b0);   // b3=1 (fa3.ha0 XOR sees 11 at bit3 when a3=1)

        // Toggle a[6:7] and b[6:7] both directions while keeping arithmetic varied
        check(8'hC0, 8'h00, 1'b0);   // a7,a6 0->1
        check(8'h00, 8'h00, 1'b0);   // a7,a6 1->0
        check(8'h00, 8'hC8, 1'b0);   // b7,b6 0->1, also b3 0->1
        check(8'h00, 8'h00, 1'b0);   // b7,b6,b3 1->0

        // Toggle a[5] 1->0 explicitly
        check(8'h20, 8'h00, 1'b0);   // a5=1
        check(8'h00, 8'h00, 1'b0);   // a5=0 (1->0)

        // Toggle b[4] 1->0 explicitly
        check(8'h00, 8'h10, 1'b0);   // b4=1
        check(8'h00, 8'h00, 1'b0);   // b4=0 (1->0)

        // Create conditions to toggle cout 0->1 and 1->0, and also sum[7] toggles
        check(8'hFF, 8'h00, 1'b1);   // 0xFF + 1 -> sum=00 cout=1 (cout 0->1, sum[7]=0)
        check(8'h00, 8'h00, 1'b0);   // return to no carry (cout 1->0)
        check(8'h80, 8'h00, 1'b0);   // sum[7]=1 (0->1)
        check(8'h7F, 8'h00, 1'b0);   // sum[7]=0 (1->0)

        // Ensure high adder internal nodes (including fa2/fa3) see activity via mixed high-nibble patterns
        // Also forces u_hi.a bits[2:3] and u_hi.b bits[2:3] to toggle (these are a[6:7], b[6:7])
        check(8'h50, 8'h50, 1'b0);   // high nibble 0x5 + 0x5 -> 0xA (toggles within u_hi)
        check(8'hA0, 8'h50, 1'b0);   // high nibble 0xA + 0x5 -> 0xF
        check(8'hF0, 8'h10, 1'b0);   // high nibble 0xF + 0x1 -> 0x0 with carry to cout (hi-stage carry propagation)
        check(8'h00, 8'h00, 1'b0);   // settle back, helps toggles down

        // Create case where low carry into high (c4=1) but overall cout=0, to exercise hi cin toggle
        check(8'h0F, 8'h00, 1'b1);   // low: 0xF + cin=1 => c4=1, high adds 0 + 0 + 1 => no final carry
        check(8'h00, 8'h00, 1'b0);   // clear

        // Additional targeted tests to hit missing u_hi.fa1 and u_hi.fa3 c1 (ha0.cout) toggles and OR 1- combinations
        // u_hi.fa1 corresponds to high-nibble bit1 => overall bit5, need a5=b5=1 to make c1=1 (ha0.cout=1), and toggle it
        // Choose low nibble sum < 16 to keep c4=0 so fa1 cin path is benign; also use nonzero values to avoid trivialities
        check(8'h20, 8'h20, 1'b0);   // bit5: a5=1 b5=1 => u_hi.fa1.ha0.cout(c1)=1, OR sees 1-
        check(8'h00, 8'h00, 1'b0);   // bit5: a5=0 b5=0 => u_hi.fa1.ha0.cout(c1)=0 (toggle 1->0)
        check(8'h20, 8'h20, 1'b0);   // bit5: back to 1 (toggle 0->1 again)

        // u_hi.fa3 corresponds to high-nibble bit3 => overall bit7, need a7=b7=1 to make c1=1 (ha0.cout=1), and toggle it
        // Keep low nibble 0 so c4=0; use 0x80 + 0x80 to also avoid involving other bits unnecessarily
        check(8'h80, 8'h80, 1'b0);   // bit7: a7=1 b7=1 => u_hi.fa3.ha0.cout(c1)=1, OR sees 1-
        check(8'h00, 8'h00, 1'b0);   // bit7: a7=0 b7=0 => u_hi.fa3.ha0.cout(c1)=0 (toggle 1->0)
        check(8'h80, 8'h80, 1'b0);   // bit7: back to 1 (toggle 0->1 again)

        if (failures == 0)
            $display("All tests passed!");
        else
            $display("Some tests failed (%0d mismatches)", failures);

        #1;
        $finish;
    end
endmodule
