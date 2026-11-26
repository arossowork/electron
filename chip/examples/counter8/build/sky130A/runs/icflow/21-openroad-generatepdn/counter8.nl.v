module counter8 (clk,
    en,
    rst,
    count,
    VPWR,
    VGND);
 input clk;
 input en;
 input rst;
 output [7:0] count;
 inout VPWR;
 inout VGND;

 wire _00_;
 wire _01_;
 wire _02_;
 wire _03_;
 wire _04_;
 wire _05_;
 wire _06_;
 wire _07_;
 wire _08_;
 wire _09_;
 wire _10_;
 wire _11_;
 wire _12_;
 wire _13_;
 wire _14_;
 wire _15_;
 wire _16_;
 wire _17_;
 wire _18_;
 wire _19_;
 wire _20_;
 wire _21_;
 wire _22_;
 wire _23_;
 wire _24_;
 wire _25_;
 wire _26_;

 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_0_Left_9 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_0_Right_0 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_1_Left_10 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_1_Right_1 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_2_Left_11 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_2_Right_2 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_3_Left_12 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_3_Right_3 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_4_Left_13 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_4_Right_4 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_5_Left_14 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_5_Right_5 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_6_Left_15 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_6_Right_6 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_7_Left_16 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_7_Right_7 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_8_Left_17 ();
 sky130_fd_sc_hd__decap_3 PHY_EDGE_ROW_8_Right_8 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_0_18 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_2_19 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_4_20 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_6_21 ();
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_8_22 ();
 sky130_fd_sc_hd__xnor2_1 _27_ (.A(count[0]),
    .B(en),
    .Y(_08_));
 sky130_fd_sc_hd__nor2_1 _28_ (.A(rst),
    .B(_08_),
    .Y(_07_));
 sky130_fd_sc_hd__nand2_1 _29_ (.A(count[3]),
    .B(count[4]),
    .Y(_15_));
 sky130_fd_sc_hd__o21ai_0 _30_ (.A1(_09_),
    .A2(_15_),
    .B1(count[5]),
    .Y(_16_));
 sky130_fd_sc_hd__or3_1 _31_ (.A(count[5]),
    .B(_09_),
    .C(_15_),
    .X(_17_));
 sky130_fd_sc_hd__a21oi_2 _32_ (.A1(_16_),
    .A2(_17_),
    .B1(rst),
    .Y(_04_));
 sky130_fd_sc_hd__nand3_1 _33_ (.A(count[3]),
    .B(count[4]),
    .C(count[5]),
    .Y(_18_));
 sky130_fd_sc_hd__o21ai_0 _34_ (.A1(_09_),
    .A2(_18_),
    .B1(count[6]),
    .Y(_19_));
 sky130_fd_sc_hd__or3_1 _35_ (.A(count[6]),
    .B(_09_),
    .C(_18_),
    .X(_20_));
 sky130_fd_sc_hd__a21oi_2 _36_ (.A1(_19_),
    .A2(_20_),
    .B1(rst),
    .Y(_03_));
 sky130_fd_sc_hd__inv_1 _37_ (.A(count[3]),
    .Y(_21_));
 sky130_fd_sc_hd__xnor2_1 _38_ (.A(_21_),
    .B(_09_),
    .Y(_22_));
 sky130_fd_sc_hd__nand4_4 _39_ (.A(count[1]),
    .B(count[0]),
    .C(count[2]),
    .D(en),
    .Y(_09_));
 sky130_fd_sc_hd__nor2_1 _40_ (.A(rst),
    .B(_22_),
    .Y(_02_));
 sky130_fd_sc_hd__o21ai_0 _41_ (.A1(_21_),
    .A2(_09_),
    .B1(count[4]),
    .Y(_23_));
 sky130_fd_sc_hd__or3_1 _42_ (.A(_21_),
    .B(count[4]),
    .C(_09_),
    .X(_24_));
 sky130_fd_sc_hd__a21oi_2 _43_ (.A1(_23_),
    .A2(_24_),
    .B1(rst),
    .Y(_01_));
 sky130_fd_sc_hd__nand2_1 _44_ (.A(count[0]),
    .B(en),
    .Y(_25_));
 sky130_fd_sc_hd__xor2_1 _45_ (.A(count[1]),
    .B(_25_),
    .X(_26_));
 sky130_fd_sc_hd__nor2_1 _46_ (.A(rst),
    .B(_26_),
    .Y(_00_));
 sky130_fd_sc_hd__nand4_1 _47_ (.A(count[3]),
    .B(count[4]),
    .C(count[5]),
    .D(count[6]),
    .Y(_10_));
 sky130_fd_sc_hd__o21ai_0 _48_ (.A1(_09_),
    .A2(_10_),
    .B1(count[7]),
    .Y(_11_));
 sky130_fd_sc_hd__or3_1 _49_ (.A(count[7]),
    .B(_09_),
    .C(_10_),
    .X(_12_));
 sky130_fd_sc_hd__a21oi_2 _50_ (.A1(_11_),
    .A2(_12_),
    .B1(rst),
    .Y(_06_));
 sky130_fd_sc_hd__nand3_1 _51_ (.A(count[1]),
    .B(count[0]),
    .C(en),
    .Y(_13_));
 sky130_fd_sc_hd__xor2_1 _52_ (.A(count[2]),
    .B(_13_),
    .X(_14_));
 sky130_fd_sc_hd__nor2_1 _53_ (.A(rst),
    .B(_14_),
    .Y(_05_));
 sky130_fd_sc_hd__dfxtp_1 _54_ (.CLK(clk),
    .D(_07_),
    .Q(count[0]));
 sky130_fd_sc_hd__dfxtp_1 _55_ (.CLK(clk),
    .D(_00_),
    .Q(count[1]));
 sky130_fd_sc_hd__dfxtp_1 _56_ (.CLK(clk),
    .D(_05_),
    .Q(count[2]));
 sky130_fd_sc_hd__dfxtp_1 _57_ (.CLK(clk),
    .D(_02_),
    .Q(count[3]));
 sky130_fd_sc_hd__dfxtp_1 _58_ (.CLK(clk),
    .D(_01_),
    .Q(count[4]));
 sky130_fd_sc_hd__dfxtp_1 _59_ (.CLK(clk),
    .D(_04_),
    .Q(count[5]));
 sky130_fd_sc_hd__dfxtp_1 _60_ (.CLK(clk),
    .D(_03_),
    .Q(count[6]));
 sky130_fd_sc_hd__dfxtp_1 _61_ (.CLK(clk),
    .D(_06_),
    .Q(count[7]));
endmodule
