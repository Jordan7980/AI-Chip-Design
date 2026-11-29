module adder8(input wire [7:0] a, input wire [7:0] b, input wire cin, output wire [7:0] sum, output wire cout);
    wire c4;

    adder4 u_lo (
        .a   (a[3:0]),
        .b   (b[3:0]),
        .cin (cin),
        .sum (sum[3:0]),
        .cout(c4)
    );

    adder4 u_hi (
        .a   (a[7:4]),
        .b   (b[7:4]),
        .cin (c4),
        .sum (sum[7:4]),
        .cout(cout)
    );
endmodule
